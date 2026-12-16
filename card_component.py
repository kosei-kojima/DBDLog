from typing import Optional

def create_card(card_id: str, header: dict, sections: list) -> dict:
    return {
        "hostAppDataAction": {
            "chatDataAction": {
                "createMessageAction": {
                    "message":{
                        "cardsV2": [
                            {
                            "cardId": card_id,
                            "card": {
                                "header": header,
                                "sections": sections,
                            },
                            }
                        ]
                    }
                }
            }
        }
    }
    
def header(title: str, subtitle: str = "", imageUrl: str = "") -> dict:
    return {
        "title": title,
        "subtitle": subtitle,
        "imageUrl": imageUrl,
        "imageType": "CIRCLE"
    }
    
def text_input(name: str, label: str, hint: str = "", value: str = "") -> dict:
    return {
        "textInput": {
            "name": name,
            "label": label,
            "type": "SINGLE_LINE",
            "hintText": hint,
            "value": value
        }
    }
    
def button(text: str, function: str, color: Optional[dict[str,float]] = None) -> dict:
    DEFAULT_BLUE = {"red": 0.102,"green": 0.451,"blue": 0.910,"alpha": 1.0}
    return {
        "text": text,
        "color": color or DEFAULT_BLUE,
        "onClick": {
            "action": {
                "function": "https://dbd-log-kncmmn6wjq-an.a.run.app",
                "parameters": [{"key": "action", "value": function}],
            }
        }
    }
    
def button_list(buttons: list[dict]) -> dict:
    return {"buttonList": {"buttons": buttons}}