from types import SimpleNamespace

from src.services.AIService import AIService


def test_generate_extracts_text_from_list_response_blocks():
    service = AIService.__new__(AIService)
    service.invoke_with_fallback = lambda prompt, model_name=None: SimpleNamespace(
        content=[
            {"type": "text", "text": "First "},
            {"type": "image", "data": "ignored"},
            SimpleNamespace(type="text", text="part."),
        ]
    )

    assert service.generate("prompt") == "First part."


def test_generate_returns_empty_text_when_list_has_no_text_blocks():
    service = AIService.__new__(AIService)
    service.invoke_with_fallback = lambda prompt, model_name=None: SimpleNamespace(
        content=[{"type": "image", "data": "ignored"}]
    )

    assert service.generate("prompt") == ""
