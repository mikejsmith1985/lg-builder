# Unit tests for the reply-bridge guard that prevents redundant LLM classification calls.
#
# Without this guard, a stale leftover reply for a still-pending checkpoint (e.g. from a previous
# run still sitting in the Discord channel) was re-classified on every poll — an expensive LLM
# call each cycle that starved the runner's other work.

from discord_reply_bridge import DiscordReplyBridge


def _make_bridge() -> DiscordReplyBridge:
    return DiscordReplyBridge(bot_token="tok", channel_id="ch")


def test_should_classify_reply_true_for_pending_checkpoint_new_reply():
    bridge = _make_bridge()
    assert bridge._should_classify_reply({"approval_status": "pending"}, "ckpt_1", "msg_1") is True


def test_should_classify_reply_true_for_new_message_even_on_resolved_checkpoint():
    # A NEWER reply (new message id) must still be classifiable even if the checkpoint was
    # already resolved, so the latest-response / reopen policies can override the prior decision.
    bridge = _make_bridge()
    assert bridge._should_classify_reply({"approval_status": "approved"}, "ckpt_1", "msg_new") is True


def test_should_classify_reply_false_for_already_classified_pair():
    # The starvation case: a stale reply for a still-pending checkpoint is classified at most once.
    bridge = _make_bridge()
    pending_payload = {"approval_status": "pending"}
    assert bridge._should_classify_reply(pending_payload, "ckpt_1", "msg_1") is True
    bridge._classified_reply_keys.add("ckpt_1:msg_1")
    assert bridge._should_classify_reply(pending_payload, "ckpt_1", "msg_1") is False
    # A different reply on the same checkpoint is still eligible for classification.
    assert bridge._should_classify_reply(pending_payload, "ckpt_1", "msg_2") is True


def test_missing_approval_status_defaults_to_pending_and_is_classifiable():
    bridge = _make_bridge()
    assert bridge._should_classify_reply({}, "ckpt_9", "msg_9") is True
