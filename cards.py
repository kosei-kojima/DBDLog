import card_component as cc

def setting_card() -> dict:
    card_header = cc.header(title="設定", subtitle="必要な項目を入力してください。")
    
    sections = [
        {
            "widgets": [
                cc.text_input(name="to_email", label="メールアドレス", hint="example@domain.com"),
                cc.button_list(
                    [
                        cc.button(text="保存",function="save_setting"),
                    ]
                ),
            ]
        }
    ]
    
    return cc.create_card(
        card_id="setting", header=card_header, sections=sections
    )