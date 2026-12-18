import html
import json
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request as UrlRequest, urlopen

import cards
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.cloud import firestore
from google.oauth2 import id_token

GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
GOOGLE_OAUTH_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
OAUTH_STATE_TTL = timedelta(minutes=10)
OAUTH_STATE_COLLECTION = "oauth-states"
OAUTH_TOKEN_COLLECTION = "oauth-tokens"


def get_oauth_settings() -> Optional[tuple[str, str, str]]:
    client_id = os.environ.get("OAUTH_CLIENT_ID")
    client_secret = os.environ.get("OAUTH_CLIENT_SECRET")
    redirect_uri = os.environ.get("OAUTH_REDIRECT_URI")
    if not client_id or not client_secret or not redirect_uri:
        missing = [
            name
            for name, value in (
                ("OAUTH_CLIENT_ID", client_id),
                ("OAUTH_CLIENT_SECRET", client_secret),
                ("OAUTH_REDIRECT_URI", redirect_uri),
            )
            if not value
        ]
        logging.error("OAuth configuration is missing environment variables: %s", ", ".join(missing))
        return None
    return client_id, client_secret, redirect_uri


def get_oauth_callback_path() -> str:
    return urlsplit(os.environ.get("OAUTH_REDIRECT_URI", "")).path


def begin_oauth_authorization(user_id: str, db: firestore.Client, message_name: str, tasks: list[dict[str, str]], issues: str, tomorrow: str, feeling: str, report: str) -> dict[str, Any]:
    settings = get_oauth_settings()
    if settings is None:
        return cards.log_card(
            tasks=tasks,
            issues=issues,
            tomorrow=tomorrow,
            feeling=feeling,
            report_preview=report,
            send_status="Gmail連携の設定が不足しています。管理者にお問い合わせください。",
            is_update=True,
            message_name=message_name,
        )

    client_id, _, redirect_uri = settings
    state = secrets.token_urlsafe(32)
    db.collection(OAUTH_STATE_COLLECTION).document(state).set({
        "user_id": user_id,
        "expires_at": datetime.now(timezone.utc) + OAUTH_STATE_TTL,
    })
    authorization_url = f"{GOOGLE_OAUTH_AUTH_URL}?{urlencode({
        'client_id': client_id,
        'redirect_uri': redirect_uri,
        'response_type': 'code',
        'scope': GMAIL_SEND_SCOPE,
        'access_type': 'offline',
        'prompt': 'consent',
        'include_granted_scopes': 'true',
        'state': state,
    })}"
    return cards.log_card(
        tasks=tasks,
        issues=issues,
        tomorrow=tomorrow,
        feeling=feeling,
        report_preview=report,
        authorization_url=authorization_url,
        is_update=True,
        message_name=message_name,
    )


def _post_oauth_form(values: dict[str, str]) -> dict[str, Any]:
    request = UrlRequest(
        GOOGLE_OAUTH_TOKEN_URL,
        data=urlencode(values).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urlopen(request, timeout=15) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Google OAuth returned a non-object response")
    return payload


def _consume_oauth_state(db: firestore.Client, state: str) -> Optional[dict[str, Any]]:
    state_ref = db.collection(OAUTH_STATE_COLLECTION).document(state)

    @firestore.transactional
    def consume(transaction: firestore.Transaction) -> Optional[dict[str, Any]]:
        snapshot = state_ref.get(transaction=transaction)
        if not snapshot.exists:
            return None
        state_data = snapshot.to_dict() or {}
        transaction.delete(state_ref)
        return state_data

    state_data = consume(db.transaction())
    if state_data is None:
        return None
    expires_at = state_data.get("expires_at")
    if not isinstance(expires_at, datetime):
        return None
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        return None
    return state_data


def _oauth_callback_page(message: str, status: int = 200) -> tuple[str, int, dict[str, str]]:
    body = (
        "<!doctype html><html lang=\"ja\"><meta charset=\"utf-8\">"
        "<title>Gmail連携</title><body><p>"
        f"{html.escape(message)}"
        "</p></body></html>"
    )
    return body, status, {
        "Cache-Control": "no-store",
        "Content-Type": "text/html; charset=utf-8",
        "Referrer-Policy": "no-referrer",
    }


def oauth_error_code(error: HTTPError) -> Optional[str]:
    try:
        payload = json.loads(error.read().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    code = payload.get("error")
    return code if isinstance(code, str) else None


def handle_oauth_callback(request: Any) -> tuple[str, int, dict[str, str]]:
    state = request.args.get("state")
    if not state:
        return _oauth_callback_page("認証状態を確認できません。Chatからもう一度連携してください。", 400)

    db = firestore.Client(database="dbd-log-setting-data")
    state_data = _consume_oauth_state(db, state)
    if state_data is None:
        return _oauth_callback_page("認証リンクの有効期限が切れました。Chatからもう一度連携してください。", 400)

    if request.args.get("error"):
        return _oauth_callback_page("Gmail連携はキャンセルされました。Chatに戻って再度お試しください。")

    code = request.args.get("code")
    user_id = state_data.get("user_id")
    if not code or not isinstance(user_id, str):
        return _oauth_callback_page("認証結果を確認できません。Chatからもう一度連携してください。", 400)

    settings = get_oauth_settings()
    if settings is None:
        return _oauth_callback_page("Gmail連携のサーバー設定が不足しています。管理者にお問い合わせください。", 500)
    client_id, client_secret, redirect_uri = settings
    try:
        token_data = _post_oauth_form({
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        })
    except HTTPError as error:
        logging.error("Google OAuth code exchange failed with HTTP %s", error.code)
        return _oauth_callback_page("Googleとの認証に失敗しました。Chatからもう一度お試しください。", 502)
    except URLError:
        logging.error("Could not connect to Google OAuth token endpoint")
        return _oauth_callback_page("Googleに接続できませんでした。時間をおいて再度お試しください。", 502)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        logging.exception("Google OAuth returned an invalid token response")
        return _oauth_callback_page("Googleから不正な認証応答が返されました。", 502)

    access_token = token_data.get("access_token")
    granted_scopes = token_data.get("scope")
    if (
        not isinstance(access_token, str)
        or not isinstance(granted_scopes, str)
        or GMAIL_SEND_SCOPE not in granted_scopes.split()
    ):
        return _oauth_callback_page("Gmail送信の権限が確認できませんでした。", 403)

    document_id = user_id.rsplit("/", 1)[-1]
    if not document_id:
        return _oauth_callback_page("Chatユーザーを特定できませんでした。", 400)
    token_ref = db.collection(OAUTH_TOKEN_COLLECTION).document(document_id)
    existing_token = token_ref.get().to_dict() or {}
    refresh_token = token_data.get("refresh_token") or existing_token.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token:
        return _oauth_callback_page("更新用トークンを取得できませんでした。Googleアカウントの連携を再試行してください。", 502)

    token_ref.set({
        "refresh_token": refresh_token,
        "updated_at": datetime.now(timezone.utc),
    }, merge=True)
    return _oauth_callback_page("Gmail連携が完了しました。Chatに戻り、「日報を送信」をもう一度押してください。")


def refresh_google_access_token(refresh_token: str, settings: tuple[str, str, str]) -> str:
    client_id, client_secret, _ = settings
    token_data = _post_oauth_form({
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    })
    access_token = token_data.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise ValueError("Google OAuth token response did not contain an access token")
    return access_token


def verify_chat_request(request: Any) -> bool:
    service_account_email = os.environ.get("CHAT_SERVICE_ACCOUNT_EMAIL")
    if not service_account_email:
        raise RuntimeError("CHAT_SERVICE_ACCOUNT_EMAIL is not configured")
    endpoint_url = os.environ.get("CHAT_ENDPOINT_URL")
    if not endpoint_url:
        raise RuntimeError("CHAT_ENDPOINT_URL is not configured")
    endpoint_alias_url = os.environ.get("CHAT_ENDPOINT_ALIAS_URL")
    endpoint_urls = tuple(url for url in (endpoint_url, endpoint_alias_url) if url)

    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        return False
    bearer_token = authorization[len("Bearer "):]
    auth_request = GoogleAuthRequest()
    claims = None
    for endpoint in endpoint_urls:
        try:
            claims = id_token.verify_oauth2_token(
                bearer_token,
                auth_request,
                audience=endpoint,
            )
            break
        except ValueError:
            continue
    if claims is None:
        logging.warning("Chat ID token validation failed for configured endpoint audiences")
        return False

    email_matches = claims.get("email") == service_account_email
    email_verified = claims.get("email_verified") is True
    if not email_matches or not email_verified:
        logging.warning(
            "Chat ID token service account claims rejected: email_matches=%s email_verified=%s",
            email_matches,
            email_verified,
        )
    return email_matches and email_verified
