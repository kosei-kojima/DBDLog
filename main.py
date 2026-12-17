import base64
import json
import logging
from datetime import datetime
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest, urlopen
from zoneinfo import ZoneInfo

import cards
import log_template
import functions_framework
from google.cloud import firestore

GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"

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


def _message_response(event: dict[str, Any], text: str) -> dict[str, Any]:
    message = {"text": text}
    if "commonEventObject" not in event and "chat" not in event:
        return message
    return {
        "hostAppDataAction": {
            "chatDataAction": {
                "createMessageAction": {"message": message},
            }
        }
    }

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

    authorization = event.get("authorizationEventObject") or {}
    authorized_scopes = authorization.get("authorizedScopes") or []
    access_token = authorization.get("userOAuthToken")
    logging.info(
        "submitLog authorization state: gmail_send_authorized=%s user_oauth_token_present=%s",
        GMAIL_SEND_SCOPE in authorized_scopes,
        isinstance(access_token, str) and bool(access_token),
    )
    if GMAIL_SEND_SCOPE not in authorized_scopes:
        auth_url = "https://myaccount.google.com/permissions"
        return {
            "action": {
                "navigations": [
                    {
                        "pushCard": {
                            "header": {
                                "title": "Gmail 送信の権限が必要です",
                                "subtitle": "以下のボタンから許可してください",
                            },
                            "sections": [
                                {
                                    "widgets": [
                                        {
                                            "textParagraph": {
                                                "text": "あなたのメールアドレスから日報を送信するため、Gmail の送信権限を許可してください。"
                                            }
                                        },
                                        {
                                            "buttonList": {
                                                "buttons": [
                                                    {
                                                        "text": "権限を許可する",
                                                        "onClick": {
                                                            "openLink": {
                                                                "url": auth_url,
                                                                "openAs": "FULL_SIZE",
                                                            }
                                                        },
                                                    }
                                                ]
                                            }
                                        },
                                    ]
                                }
                            ],
                        }
                    }
                ]
            }
        }

    if not isinstance(access_token, str) or not access_token:
        logging.warning("submitLog has no user OAuth token despite the Gmail send scope being authorized")
        return _message_response(event, "Gmailの認証情報を取得できませんでした。もう一度お試しください。")
    user_id = extract_user_id(event)
    if not user_id:
        return _message_response(event, "ユーザー情報を取得できないため、日報を送信できませんでした。")
    document_id = user_id.rsplit("/", 1)[-1]
    if not document_id:
        return _message_response(event, "ユーザー情報を取得できないため、日報を送信できませんでした。")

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

    db = firestore.Client(database="dbd-log-setting-data")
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
        return {"status": "ok"}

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