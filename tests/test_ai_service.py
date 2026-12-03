from types import SimpleNamespace

from app.services import ai_service


def test_directory_grouping_prompt_has_no_private_album_assumptions(app, monkeypatch):
    captured: dict = {}

    class FakeCompletions:
        @staticmethod
        def create(**kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"groups": []}'))]
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    monkeypatch.setattr(ai_service, "_get_deepseek", lambda: fake_client)

    with app.app_context():
        result = ai_service.analyze_directory_tree("相册/\n  └── [1 photos]")

    prompt = captured["messages"][0]["content"]
    assert result == {"groups": []}
    assert "2018年美国" not in prompt
    assert "韩国_应援" not in prompt
    assert "没去应援" not in prompt
    assert "一律不导入" not in prompt
    assert "不能静默遗漏" in prompt
    assert "预览中恢复" in prompt
