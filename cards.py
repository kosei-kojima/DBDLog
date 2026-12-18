from typing import Any, Optional
from html import escape
import card_component as cc


def setting_card(user_name: str = "", to_email: str = "", message_name: Optional[str] = None) -> dict[str, Any]:
    sections = [
        {
            "header": "送信名",
            "widgets": [
                cc.text_input(
                    name="user_name",
                    label="氏名",
                    hint="例: 山田 太郎",
                    value=user_name,
                ),
            ],
        },
        {
            "header": "通知先メールアドレス",
            "widgets": [
                cc.text_input(
                    name="to_email",
                    label="メールアドレス",
                    hint="例: example@example.com",
                    value=to_email,
                ),
                {"divider": {}},
                cc.button_list(
                    [
                        cc.button(
                            text="設定を保存",
                            function="save_setting",
                        ),
                    ]
                ),
            ],
        },
    ]

    return cc.create_card(
        card_id="setting",
        header=cc.header(
            title="設定",
            subtitle="必要な項目を入力してください。",
        ),
        sections=sections,
        is_update=message_name is not None,
        message_name=message_name,
    )


def log_card(tasks: Optional[list[dict[str, str]]] = None, issues: str = "", tomorrow: str = "", feeling: str = "", report_preview: Optional[str] = None, send_status: Optional[str] = None, authorization_url: Optional[str] = None, is_update: bool = False, message_name: Optional[str] = None,) -> dict[str, Any]:
    if is_update and message_name is None:
        raise ValueError("message_nameは更新では必須項目です")

    task_list = tasks or [{"title": "", "progress": ""}]
    task_widgets = []

    for index, task in enumerate(task_list, start=1):
        if index == 1:
            row_button = cc.button(
                function="addTaskRow",
                icon_name="add",
                alt_text="業務を追加",
                extra_params={"current_count": str(len(task_list))},
                apply_default_color=False,
            )
        else:
            row_button = cc.button(
                function="removeTaskRow",
                icon_name="close",
                alt_text=f"業務{index}を削除",
                extra_params={
                    "remove_index": str(index),
                    "current_count": str(len(task_list)),
                },
                apply_default_color=False,
            )

        task_widgets.append(
            cc.decorated_text(f"<b>業務 {index}</b>", row_button)
        )
        task_widgets.append(
            cc.columns(
                [
                    cc.text_input(
                        name=f"task_title_{index}",
                        label="業務内容",
                        hint="例：○○の資料作成",
                        value=task.get("title", ""),
                    ),
                    cc.text_input(
                        name=f"task_progress_{index}",
                        label="進捗・成果",
                        hint="例：完了 / 80%",
                        value=task.get("progress", ""),
                    ),
                ]
            )
        )
        
    sections = [
        {"widgets": task_widgets},
        {
            "header": "課題・相談事項",
            "widgets": [
                cc.text_input(
                    name="issues",
                    label="課題・相談事項（複数行可）",
                    hint="困っていることや共有事項を何行でも記入できます。",
                    value=issues,
                    input_type="MULTIPLE_LINE",
                ),
            ],
        },
        {
            "header": "明日の予定",
            "widgets": [
                cc.text_input(
                    name="tomorrow",
                    label="明日の予定（複数行可）",
                    hint="明日のタスクや予定を何行でも記入できます。",
                    value=tomorrow,
                    input_type="MULTIPLE_LINE",
                ),
            ],
        },
        {
            "header": "所感",
            "widgets": [
                cc.text_input(
                    name="feeling",
                    label="所感（複数行可）",
                    hint="本日の気づきや振り返りを入力してください。",
                    value=feeling,
                    input_type="MULTIPLE_LINE",
                ),
            ],
        },
    ]
    if report_preview is not None:
        sections.append(
            {
                "header": "日報プレビュー",
                "widgets": [
                    {
                        "textParagraph": {
                            "text": escape(report_preview).replace("\n", "<br>"),
                        }
                    }
                ],
            }
        )
    if send_status is not None:
        sections.append(
            {
                "widgets": [
                    {
                        "textParagraph": {
                            "text": escape(send_status),
                        }
                    }
                ]
            }
        )
    if authorization_url is not None:
        sections.append(
            {
                "header": "Gmail連携",
                "widgets": [
                    {
                        "textParagraph": {
                            "text": "Googleアカウントを連携後、同じフォームの「日報を送信」をもう一度押してください。",
                        }
                    },
                    {
                        "buttonList": {
                            "buttons": [
                                {
                                    "text": "Googleアカウントを連携",
                                    "onClick": {
                                        "openLink": {"url": authorization_url},
                                    },
                                }
                            ]
                        }
                    },
                ],
            }
        )
    sections.append(
        {
            "widgets": [
                cc.button_list(
                    [
                        cc.button(
                            text="日報を送信",
                            function="submitLog",
                            extra_params={"current_count": str(len(task_list))},
                        ),
                        cc.button(
                            text="現在の文章を確認",
                            function="showText",
                            extra_params={"current_count": str(len(task_list))},
                            apply_default_color=False,
                        ),
                        cc.button(
                            text="設定を変更",
                            function="change_setting",
                            apply_default_color=False,
                        ),
                    ]
                )
            ],
        },
    )

    return cc.create_card(
        card_id="log",
        header=cc.header(
            title="日報入力",
            subtitle="業務内容と進捗を入力してください。",
        ),
        sections=sections,
        is_update=is_update,
        message_name=message_name,
    )