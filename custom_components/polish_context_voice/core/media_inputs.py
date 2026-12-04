"""Use the input names reported by one native HA media player."""

import re

from .nlu.normalize import normalize

SELECT_SOURCE = 2048


def source_options(attributes):
    features = attributes.get("supported_features")
    options = attributes.get("source_list")
    if not isinstance(features, int) or not features & SELECT_SOURCE:
        return ()
    if not isinstance(options, (list, tuple)):
        return ()
    return tuple(option for option in options if isinstance(option, str) and option.strip())


def match_sources(options, text):
    def key(value):
        value = normalize(re.sub(r"[-_]", " ", value))
        return re.sub(r"^hdmi(?=[0-9])", "hdmi ", value)

    requested = key(text)
    return tuple(dict.fromkeys(option for option in options if key(option) == requested))
