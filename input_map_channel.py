"""
Channel-based InputMap API for explicitly registered input maps.

Unlike the context-based input_map(), channels are registered by name and
can be managed independently of Talon contexts. Multiple channels can be
active simultaneously, each processing inputs independently.

The registry and each channel's state are read and changed under input-map's
lock (`state_lock`). Listeners hear a mode change once it's let go, through
`input_map_run_event`.
"""
import functools
import time
from talon import actions
from .input_map import InputMap, InputMapEvent
from .input_map_parse import build_legend, mode_entries, with_phrases, state_lock, locked, fire, run_event, same_callback, notify

# Registry of channel name -> InputMap instance
_channels: dict[str, InputMap] = {}

# Per-channel event callbacks, kept apart from the channels: a listener
# can subscribe before its channel exists, and outlives it.
_channel_callbacks: dict[str, list[callable]] = {}

# Channels an input was dropped on since they were last registered: said once
_dropped: set[str] = set()


def _instance(channel: str) -> InputMap:
    """Under the lock"""
    if channel not in _channels:
        raise ValueError(f"Channel '{channel}' not registered")
    return _channels[channel]


def channel_register(channel: str, input_map: dict, mode: str = None):
    """Register an input map under a channel name, in place of one already
    there, whose pending timers are cancelled and whose phrases stay. It
    starts in `mode` when it has it, else in its first. Its listeners hear
    that as one mode change."""
    def register():
        def event_trigger(event: InputMapEvent):
            channel_event_trigger(channel, event)
        instance = InputMap(event_trigger=event_trigger)
        old = _channels.get(channel)
        instance.setup(input_map, mode, old.phrases if old is not None else None)
        _channels[channel] = instance
        _dropped.discard(channel)
        if old is not None:
            old.close()
        _mode_changed(channel, instance.current_mode or "")
    locked(register)


def channel_unregister(channel: str):
    """Remove a channel from the registry, its pending timers cancelled. Its
    event callbacks stay."""
    with state_lock:
        instance = _channels.pop(channel, None)
        if instance is not None:
            instance.close()


def channel_list() -> list[str]:
    """Return list of registered channel names."""
    with state_lock:
        return list(_channels.keys())


def channel_get(channel: str, mode: str = None) -> dict:
    """Get input map dict for a channel/mode."""
    with state_lock:
        input_map = _instance(channel).input_map_user_ref
    if mode:
        if mode in input_map:
            return input_map[mode]
        raise ValueError(f"Mode '{mode}' not found in channel '{channel}'")
    return input_map


def channel_handle(
    channel: str,
    input_name: str,
    power: float = None,
    f0: float = None,
    f1: float = None,
    f2: float = None,
    x: float = None,
    y: float = None,
    value: float = None
):
    """Execute input handling for a specific channel, as an "input" job,
    timed now. On a channel not registered it's dropped, said once until
    the channel is registered."""
    at = time.monotonic()
    with state_lock:
        instance = _channels.get(channel)
    if instance is None:
        _drop(channel, input_name)
        return
    instance.execute(input_name, power, f0, f1, f2, x, y, value, at)


def _drop(channel: str, input_name: str):
    with state_lock:
        if channel in _dropped:
            return
        _dropped.add(channel)
    print(f"input_map_channel: '{input_name}' dropped, channel '{channel}' isn't registered")


def channel_handler(channel: str):
    """`handler(name, power=None, f0=None, f1=None, f2=None, x=None, y=None,
    value=None)`: `channel_handle` for `channel`, a plain call. Fetched once,
    it skips an action dispatch per input. It finds the channel at each call,
    so it holds across a register in place or before one."""
    return functools.partial(channel_handle, channel)


def _mode_changed(channel: str, mode: str):
    """Listeners hear it once the lock is let go, through `input_map_run_event`"""
    event = InputMapEvent(type="mode_change", mode=mode)
    fire(lambda: run_event(lambda: channel_event_trigger(channel, event)))


def channel_mode_set(channel: str, mode: str):
    """Set the mode for a specific channel."""
    def mode_set():
        instance = _instance(channel)
        if mode not in instance.input_map_user_ref:
            raise ValueError(f"Mode '{mode}' not found in channel '{channel}'")
        instance.setup_mode(mode)
        _mode_changed(channel, mode)
    locked(mode_set)


def channel_mode_get(channel: str) -> str:
    """Get the current mode for a specific channel."""
    with state_lock:
        return _instance(channel).current_mode


def channel_mode_revert(channel: str) -> str:
    """Revert to the previous mode for a specific channel."""
    def revert():
        instance = _instance(channel)
        if instance.previous_mode is not None:
            instance.setup_mode(instance.previous_mode)
            _mode_changed(channel, instance.current_mode)
        return instance.current_mode
    return locked(revert)


def channel_mode_cycle(channel: str) -> str:
    """Cycle to the next mode for a specific channel."""
    def cycle():
        instance = _instance(channel)
        modes = list(instance.input_map_user_ref.keys())
        current_mode = instance.current_mode
        if current_mode not in modes:
            raise ValueError(f"Mode '{current_mode}' not found in channel '{channel}'")
        next_mode = modes[(modes.index(current_mode) + 1) % len(modes)]
        instance.setup_mode(next_mode)
        _mode_changed(channel, next_mode)
        return next_mode
    return locked(cycle)


def channel_get_legend(channel: str, mode: str = None) -> dict[str, str]:
    """Get the legend for a channel's input map."""
    with state_lock:
        instance = _instance(channel)
        input_map, current = instance.input_map_user_ref, instance.current_mode
        phrases = dict(instance.phrases)
    return build_legend(with_phrases(mode_entries(input_map, mode, lambda: current), phrases))


def _phrases_set(channel: str, change):
    def run():
        instance = _instance(channel)
        phrases = dict(instance.phrases)
        change(phrases)
        if phrases == instance.phrases:
            return
        instance.set_phrases(phrases)
        event = InputMapEvent(type="phrase_change", mode=instance.current_mode or "")
        fire(lambda: run_event(lambda: channel_event_trigger(channel, event)))
    locked(run)


def channel_phrase_set(channel: str, input_name: str, phrase: str):
    _phrases_set(channel, lambda phrases: phrases.update({input_name: phrase}))


def channel_phrase_clear(channel: str, input_name: str = ""):
    _phrases_set(channel, lambda phrases: phrases.pop(input_name, None) if input_name else phrases.clear())


def channel_phrases(channel: str) -> dict:
    with state_lock:
        return dict(_instance(channel).phrases)


def channel_event_register(channel: str, on_input: callable):
    """Register an event callback for a channel, registered yet or not."""
    with state_lock:
        _channel_callbacks.setdefault(channel, []).append(on_input)


def channel_event_unregister(channel: str, on_input: callable):
    """Unregister an event callback for a specific channel."""
    with state_lock:
        if channel not in _channel_callbacks:
            return
        try:
            _channel_callbacks[channel].remove(on_input)
        except ValueError:
            # A hot reload made a new function
            for subscriber in _channel_callbacks[channel]:
                if same_callback(subscriber, on_input):
                    _channel_callbacks[channel].remove(subscriber)
                    break


def channel_event_trigger(channel: str, event: InputMapEvent):
    """Trigger event callbacks for a specific channel."""
    with state_lock:
        callbacks = list(_channel_callbacks.get(channel, ()))
    notify(callbacks, event)
