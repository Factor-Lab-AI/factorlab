"""Only new detection hints may yield their name to an older explicit registration."""
from factorlab.jobs import channels


def test_unknown_adapter_keeps_precedence_over_conflicting_command(monkeypatch):
    original = dict(provider="PREVIOUS", name="trusted", installed=True, models=[], revision="a"*64,
                    description="provider", usable=True)
    monkeypatch.setattr(channels.channels_cli, "discover", lambda *_:[original])
    monkeypatch.setattr(channels, "_load_commands", lambda:[dict(provider="PREVIOUS")])
    monkeypatch.setattr(channels, "_command_record", lambda _:{**original,"name":"other","mode":"command"})
    row, = channels.catalog()
    assert row["mode"] == "cli" and row["name"] == "trusted"
