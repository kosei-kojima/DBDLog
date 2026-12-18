import base64
import html
import json
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request as UrlRequest, urlopen
from zoneinfo import ZoneInfo

import cards
import card_component
import log_template
import functions_framework
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token
from google.cloud import firestore

GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
GOOGLE_OAUTH_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
OAUTH_STATE_TTL = timedelta(minutes=10)
OAUTH_STATE_COLLECTION = "oauth-states"
OAUTH_TOKEN_COLLECTION = "oauth-tokens"

def extract_user_id(event: dict[str, Any]) -> Optional[str]:
    chat_event = event.get("chat") or {}
    user = (
        chat_event.get("user")
        or (chat_event.get("buttonClickedPayload") or {}).get("user")
        or (chat_event.get("addedToSpacePayload") or {}).get("user")
        or (chat_event.get("messagePayload") or {}).get("user")
        or event.get("user")
        or {}
    )
    user_name = user.get("name")
    return user_name if isinstance(user_name, str) and user_name else None


def _text_input_value(form_inputs: dict[str, Any], legacy_inputs: dict[str, Any], name: str) -> str:
    input_data = form_inputs.get(name) or {}
    string_inputs = input_data.get("stringInputs") or {}
    values = string_inputs.get("value") or []
    if values and isinstance(values[0], str):
        return values[0]

    legacy_value = legacy_inputs.get(name, "")
    if isinstance(legacy_value, list):
        legacy_value = legacy_value[0] if legacy_value else ""
    return legacy_value if isinstance(legacy_value, str) else ""


def extract_setting_values(event: dict[str, Any]) -> dict[str, str]:
    common_event = event.get("commonEventObject") or {}
    legacy_common = event.get("common") or {}
    form_inputs = (
        common_event.get("formInputs")
        or legacy_common.get("formInputs")
        or event.get("formInputs")
        or {}
    )
    legacy_inputs = event.get("formInput") or {}

    return {
        name: _text_input_value(form_inputs, legacy_inputs, name)
        for name in ("user_name", "to_email")
    }

def clicked_action_name(event: dict[str, Any]) -> Optional[str]:
    chat_event = event.get("chat") or {}
    is_click = (
        event.get("type") == "CARD_CLICKED"
        or "buttonClickedPayload" in chat_event
    )
    if not is_click:
        return None

    action = event.get("action") or {}
    common_event = event.get("commonEventObject") or {}
    parameters = common_event.get("parameters") or {}
    action_name = (
        parameters.get("action")
        or common_event.get("invokedFunction")
        or action.get("actionMethodName")
    )
    return action_name if isinstance(action_name, str) else None


def extract_message_name(event: dict[str, Any]) -> Optional[str]:
    chat_event = event.get("chat") or {}
    button_payload = chat_event.get("buttonClickedPayload") or {}
    message = (
        button_payload.get("message")
        or (chat_event.get("messagePayload") or {}).get("message")
        or event.get("message")
        or {}
    )
    message_name = message.get("name")
    return message_name if isinstance(message_name, str) and message_name else None


def is_save_setting_click(event: dict[str, Any]) -> bool:
    return clicked_action_name(event) == "save_setting"


def _message_response(event: dict[str, Any], text: str, cards_v2: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    message: dict[str, Any] = {"text": text}
    if cards_v2:
        message["cardsV2"] = cards_v2
    if "commonEventObject" not in event and "chat" not in event:
        return message
    return {
        "hostAppDataAction": {
            "chatDataAction": {
                "createMessageAction": {"message": message},
            }
        }
    }


def _oauth_settings() -> Optional[tuple[str, str, str]]:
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


def _begin_oauth_authorization(
    event: dict[str, Any],
    user_id: str,
    db: firestore.Client,
) -> dict[str, Any]:
    settings = _oauth_settings()
    if settings is None:
        return _message_response(event, "Gmail連携の設定が不足しています。管理者にお問い合わせください。")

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
    auth_card = [
        {
            "cardId": "gmail-oauth-link",
            "card": {
                "header": {
                    "title": "Gmail連携が必要です",
                    "subtitle": "あなたのアカウントから日報を送信します。",
                },
                "sections": [
                    {
                        "widgets": [
                            {
                                "textParagraph": {
                                    "text": "Googleの認可画面でGmail送信を許可してください。完了後、Chatに戻って「日報を送信」をもう一度押してください。"
                                }
                            },
                            {
                                "buttonList": {
                                    "buttons": [
                                        {
                                            "text": "Googleアカウントを連携",
                                            "onClick": {
                                                "openLink": {
                                                    "url": authorization_url,
                                                }
                                            },
                                        }
                                    ]
                                }
                            },
                        ]
                    }
                ],
            },
        }
    ]
    return _message_response(
        event,
        "日報を送信するにはGmail連携が必要です。",
        cards_v2=auth_card,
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


def _oauth_error_code(error: HTTPError) -> Optional[str]:
    try:
        payload = json.loads(error.read().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    code = payload.get("error")
    return code if isinstance(code, str) else None


def handle_oauth_callback(request: Any):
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

    settings = _oauth_settings()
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


def _refresh_google_access_token(refresh_token: str, settings: tuple[str, str, str]) -> str:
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


def _verify_chat_request(request: Any) -> bool:
    service_account_email = os.environ.get("CHAT_SERVICE_ACCOUNT_EMAIL")
    if not service_account_email:
        raise RuntimeError("CHAT_SERVICE_ACCOUNT_EMAIL is not configured")

    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        return False
    bearer_token = authorization[len("Bearer "):]
    try:
        claims = id_token.verify_oauth2_token(
            bearer_token,
            GoogleAuthRequest(),
            audience=card_component.CLOUD_RUN_URL,
        )
    except ValueError:
        return False
    return (
        claims.get("email") == service_account_email
        and claims.get("email_verified") is True
    )

def handle_save_setting(event: dict[str, Any]) -> dict[str, Any]:
    user_id = extract_user_id(event)
    if not user_id:
        return _message_response(
            event,
            "ユーザー情報を取得できないため、保存できませんでした。",
        )

    message_name = extract_message_name(event)
    if not message_name:
        return _message_response(event, "設定カードを更新できませんでした。")

    setting_info = extract_setting_values(event)
    document_id = user_id.rsplit("/", 1)[-1]
    if not document_id:
        return _message_response(
            event,
            "ユーザー情報を取得できないため、保存できませんでした。",
        )

    db = firestore.Client(database="dbd-log-setting-data")
    db.collection("setting-data").document(document_id).set({
        "user_name": setting_info["user_name"],
        "to_email": setting_info["to_email"],
    }, merge=True)
    return cards.log_card(is_update=True, message_name=message_name)


def handle_task_row_change(event: dict[str, Any], action_name: str) -> dict[str, Any]:
    message_name = extract_message_name(event)
    if not message_name:
        return _message_response(event, "日報カードを更新できませんでした。")

    common_event = event.get("commonEventObject") or {}
    parameters = common_event.get("parameters") or {}
    try:
        current_count = int(parameters.get("current_count"))
    except (TypeError, ValueError):
        return _message_response(event, "情報を取得できませんでした。")
    if current_count < 1:
        return _message_response(event, "情報を取得できませんでした。")

    form_inputs = common_event.get("formInputs") or {}
    legacy_inputs = event.get("formInput") or {}
    tasks = [
        {
            "title": _text_input_value(form_inputs, legacy_inputs, f"task_title_{row_number}"),
            "progress": _text_input_value(form_inputs, legacy_inputs, f"task_progress_{row_number}"),
        }
        for row_number in range(1, current_count + 1)
    ]

    if action_name == "addTaskRow":
        tasks.append({"title": "", "progress": ""})
    elif action_name == "removeTaskRow":
        try:
            remove_index = int(parameters.get("remove_index"))
        except (TypeError, ValueError):
            return _message_response(event, "削除する行を特定できませんでした。")
        if remove_index < 2 or remove_index > current_count:
            return _message_response(event, "削除する行を特定できませんでした。")
        tasks.pop(remove_index - 1)

    return cards.log_card(
        tasks=tasks,
        issues=_text_input_value(form_inputs, legacy_inputs, "issues"),
        tomorrow=_text_input_value(form_inputs, legacy_inputs, "tomorrow"),
        feeling=_text_input_value(form_inputs, legacy_inputs, "feeling"),
        is_update=True,
        message_name=message_name,
    )

def handle_show_text(event: dict[str, Any]) -> dict[str, Any]:
    message_name = extract_message_name(event)
    if not message_name:
        return _message_response(event, "日報カードを更新できませんでした。")

    user_id = extract_user_id(event)
    if not user_id:
        return _message_response(event, "ユーザー情報を取得できないため、日報を作成できませんでした。")

    common_event = event.get("commonEventObject") or {}
    parameters = common_event.get("parameters") or {}
    try:
        current_count = int(parameters.get("current_count"))
    except (TypeError, ValueError):
        return _message_response(event, "業務行の情報を取得できませんでした。")
    if current_count < 1:
        return _message_response(event, "業務行の情報を取得できませんでした。")

    form_inputs = common_event.get("formInputs") or {}
    legacy_inputs = event.get("formInput") or {}
    tasks = [
        {
            "title": _text_input_value(form_inputs, legacy_inputs, f"task_title_{row_number}"),
            "progress": _text_input_value(form_inputs, legacy_inputs, f"task_progress_{row_number}"),
        }
        for row_number in range(1, current_count + 1)
    ]
    issues = _text_input_value(form_inputs, legacy_inputs, "issues")
    feeling = _text_input_value(form_inputs, legacy_inputs, "feeling")
    tomorrow = _text_input_value(form_inputs, legacy_inputs, "tomorrow")
    document_id = user_id.rsplit("/", 1)[-1]
    if not document_id:
        return _message_response(event, "ユーザー情報を取得できないため、日報を作成できませんでした。")

    db = firestore.Client(database="dbd-log-setting-data")
    setting_data = db.collection("setting-data").document(document_id).get()
    setting_info = setting_data.to_dict() or {}
    report = log_template.render_log(
        user_name=setting_info.get("user_name") or "",
        tasks=tasks,
        issues=issues,
        tomorrow=tomorrow,
        feeling=feeling,
    )
    return cards.log_card(
        tasks=tasks,
        issues=issues,
        tomorrow=tomorrow,
        feeling=feeling,
        report_preview=report,
        is_update=True,
        message_name=message_name,
    )

def handle_change_setting(event: dict[str, Any], update_existing_message: bool = False,) -> dict[str, Any]:
    message_name = extract_message_name(event) if update_existing_message else None
    if update_existing_message and not message_name:
        return _message_response(event, "設定カードを更新できませんでした。")

    user_id = extract_user_id(event)
    if not user_id:
        return _message_response(
            event,
            "ユーザー情報を取得できないため、設定を表示できませんでした。",
        )

    document_id = user_id.rsplit("/", 1)[-1]
    if not document_id:
        return _message_response(
            event,
            "ユーザー情報を取得できないため、設定を表示できませんでした。",
        )

    db = firestore.Client(database="dbd-log-setting-data")
    setting_data = db.collection("setting-data").document(document_id).get()
    setting_info = setting_data.to_dict() or {}
    return cards.setting_card(
        user_name=setting_info.get("user_name") or "",
        to_email=setting_info.get("to_email") or "",
        message_name=message_name,
    )

def handle_submit_log(event: dict[str, Any]) -> dict[str, Any]:
    message_name = extract_message_name(event)
    if not message_name:
        return _message_response(event, "日報カードを更新できませんでした。")

    user_id = extract_user_id(event)
    if not user_id:
        return _message_response(event, "ユーザー情報を取得できないため、日報を送信できませんでした。")
    document_id = user_id.rsplit("/", 1)[-1]
    if not document_id:
        return _message_response(event, "ユーザー情報を取得できないため、日報を送信できませんでした。")

    db = firestore.Client(database="dbd-log-setting-data")
    common_event = event.get("commonEventObject") or {}
    parameters = common_event.get("parameters") or {}
    try:
        current_count = int(parameters.get("current_count"))
    except (TypeError, ValueError):
        return _message_response(event, "業務行の情報を取得できませんでした。")
    if current_count < 1:
        return _message_response(event, "業務行の情報を取得できませんでした。")

    form_inputs = common_event.get("formInputs") or {}
    legacy_inputs = event.get("formInput") or {}
    tasks = [
        {
            "title": _text_input_value(form_inputs, legacy_inputs, f"task_title_{row_number}"),
            "progress": _text_input_value(form_inputs, legacy_inputs, f"task_progress_{row_number}"),
        }
        for row_number in range(1, current_count + 1)
    ]
    issues = _text_input_value(form_inputs, legacy_inputs, "issues")
    feeling = _text_input_value(form_inputs, legacy_inputs, "feeling")
    tomorrow = _text_input_value(form_inputs, legacy_inputs, "tomorrow")

    snapshot = db.collection("setting-data").document(document_id).get()
    setting_info = snapshot.to_dict() or {}
    recipient = setting_info.get("to_email") or ""
    if not isinstance(recipient, str):
        recipient = ""
    _, parsed_recipient = parseaddr(recipient)
    if parsed_recipient != recipient or "@" not in recipient:
        return cards.log_card(
            tasks=tasks,
            issues=issues,
            feeling=feeling,
            tomorrow=tomorrow,
            send_status="設定画面で有効な通知先メールアドレスを登録してください。",
            is_update=True,
            message_name=message_name,
        )

    report = log_template.render_log(
        user_name=setting_info.get("user_name") or "",
        tasks=tasks,
        issues=issues,
        tomorrow=tomorrow,
        feeling=feeling,
    )

    token_ref = db.collection(OAUTH_TOKEN_COLLECTION).document(document_id)
    token_data = token_ref.get().to_dict() or {}
    refresh_token = token_data.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token:
        return _begin_oauth_authorization(event, user_id, db)

    oauth_settings = _oauth_settings()
    if oauth_settings is None:
        return _message_response(event, "Gmail連携の設定が不足しています。管理者にお問い合わせください。")
    try:
        access_token = _refresh_google_access_token(refresh_token, oauth_settings)
    except HTTPError as error:
        error_code = _oauth_error_code(error)
        logging.error(
            "Google OAuth token refresh failed with HTTP %s (OAuth error: %s)",
            error.code,
            error_code or "unknown",
        )
        if error_code == "invalid_grant":
            token_ref.delete()
            return _begin_oauth_authorization(event, user_id, db)
        return _message_response(event, "Gmailの認証情報を更新できませんでした。時間をおいて再度お試しください。")
    except URLError:
        logging.error("Could not connect to Google OAuth token endpoint")
        return _message_response(event, "Googleに接続できず、メールを送信できませんでした。")
    except ValueError:
        logging.exception("Google OAuth returned an invalid token response")
        return _message_response(event, "Googleから不正な認証応答が返されました。")

    date = datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y年%m月%d日")
    subject = f"【日報】{date}"
    message = EmailMessage()
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(report)
    payload = json.dumps({
        "raw": base64.urlsafe_b64encode(message.as_bytes()).decode("ascii"),
    }).encode("utf-8")
    request = UrlRequest(
        GMAIL_SEND_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=15) as response:
            response.read()
    except HTTPError as error:
        logging.error("Gmail API returned HTTP %s while sending a daily report", error.code)
        send_status = f"メール送信に失敗しました（Gmail API: HTTP {error.code}）。"
    except URLError as error:
        logging.error("Could not connect to Gmail API: %s", error.reason)
        send_status = "Gmailに接続できず、メールを送信できませんでした。"
    else:
        send_status = f"{recipient} に日報を送信しました。"

    return cards.log_card(
        tasks=tasks,
        issues=issues,
        feeling=feeling,
        tomorrow=tomorrow,
        report_preview=report,
        send_status=send_status,
        is_update=True,
        message_name=message_name,
    )

def _is_direct_message_added(event: dict[str, Any]) -> bool:
    chat_event = event.get("chat") or {}
    added_payload = chat_event.get("addedToSpacePayload") or {}
    spaces = (
        chat_event.get("space"),
        added_payload.get("space"),
        event.get("space"),
    )
    return any(
        (space or {}).get(field) in {"DM", "DIRECT_MESSAGE"}
        for space in spaces
        for field in ("type", "spaceType")
    )

@functions_framework.http
def main(request):
    if request.method == "GET":
        if request.path == "/favicon.ico":
            return "", 204
        callback_path = urlsplit(os.environ.get("OAUTH_REDIRECT_URI", "")).path
        if callback_path and request.path == callback_path:
            return handle_oauth_callback(request)
        return {"status": "ok"}
    if request.method != "POST":
        return "Method not allowed", 405

    try:
        is_valid_chat_request = _verify_chat_request(request)
    except RuntimeError as error:
        logging.error("%s", error)
        return "Chat request authentication is not configured", 500
    if not is_valid_chat_request:
        return "Unauthorized", 401

    event = request.get_json(silent=True)
    if event is None:
        event = {}
    if not isinstance(event, dict):
        return "Expected a JSON object", 400

    action_name = clicked_action_name(event)
    logging.info("Received Google Chat action: %s", action_name or "<none>")
    if action_name == "save_setting":
        return handle_save_setting(event)
    if action_name == "change_setting":
        return handle_change_setting(event, update_existing_message=True)
    if action_name == "showText":
        return handle_show_text(event)
    if action_name in {"addTaskRow", "removeTaskRow"}:
        return handle_task_row_change(event, action_name)
    if action_name == "submitLog":
        return handle_submit_log(event)

    chat_event = event.get("chat") or {}
    is_added_to_space = (
        "addedToSpacePayload" in chat_event
        or event.get("type") == "ADDED_TO_SPACE"
    )
    if is_added_to_space and _is_direct_message_added(event):
        return handle_change_setting(event)

    logging.warning("Received a Google Chat event with no matching action")
    return {}