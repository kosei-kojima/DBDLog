import card_component as cc

def setting_card() -> dict:
    card_header = cc.header(title="設定", subtitle="必要な項目を入力してください。")
    
    sections = [
        {
            "header": "送信名",
            "widgets": [
                cc.text_input(
                    name="user_name",
                    label="氏名",
                    hint="例: 山田 太郎",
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