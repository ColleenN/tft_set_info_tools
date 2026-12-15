"""Publishing archived builds worth announcing to a Pub/Sub topic.

The message's data is the build's change record (see changes.py) as JSON.
Its attributes repeat the few fields a subscription might filter on, since
Pub/Sub filters can only see attributes.
"""

from __future__ import annotations

import json
from typing import Any

PUBLISH_TIMEOUT_SECONDS = 60


def message_attributes(record: dict[str, Any]) -> dict[str, str]:
    return {
        "channel": str(record["channel"]),
        "patch": str(record["patch"]),
        "revision": str(record["revision"]),
        "new-patch": str(bool(record["new_patch"])).lower(),
        "data-changed": str(bool(record["data_changed"])).lower(),
    }


class PubSubAnnouncer:
    """Publishes a change record to topic, a full path like projects/<project>/topics/<name>."""

    def __init__(self, topic: str, publisher=None):
        if publisher is None:
            from google.cloud import pubsub_v1

            publisher = pubsub_v1.PublisherClient()
        self.topic = topic
        self.publisher = publisher

    def __call__(self, record: dict[str, Any]) -> str:
        """Publish and wait for the message ID, so a failure surfaces in the run that archived the build."""
        data = json.dumps(record, ensure_ascii=False).encode()
        future = self.publisher.publish(self.topic, data, **message_attributes(record))
        return future.result(timeout=PUBLISH_TIMEOUT_SECONDS)
