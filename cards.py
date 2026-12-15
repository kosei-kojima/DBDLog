import card_component as cc

def setting_card() -> dict:
    card_header = cc.header(title="送信先の設定", subtitle="DBD Log")
    
    sections = [
        {
            "widgets": [
                {
                    "textParagraph": {
                        "text": "レポートを送るメールアドレスを登録します。"
                    }
                },
            ]
        },
        {
            "header": "通知先メールアドレス",
            "widgets": [
                cc.text_input(
                    name="to_email",
                    label="メールアドレス",
                    hint="例: example@example.com",
                ),
                {"divider": {}},
                cc.button_list(
                    [
                        cc.button(text="設定を保存", function="save_setting"),
                    ]
                ),
            ]
        }
    ]
    
    return cc.create_card(
        card_id="setting", header=card_header, sections=sections
    )