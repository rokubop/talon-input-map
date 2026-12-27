from talon import Module, actions, registry, settings
from .input_map import (
    input_map_mode_cycle,
    input_map_mode_get,
    input_map_mode_set,
    input_map_mode_revert,
    input_map_handle,
    input_map_event_register,
    input_map_event_unregister,
    input_map_event_trigger,
    input_map_get,
    input_map_reset,
    input_map_phrase_set,
    input_map_phrase_clear,
    input_map_phrases,
    input_map_run_coroutine,
    input_map_run_event,
    input_map_run,
    InputMapEvent,
    EVENT_TYPES,
)
from .input_map_channel import (
    channel_register,
    channel_unregister,
    channel_list,
    channel_get,
    channel_handle,
    channel_handler,
    channel_mode_set,
    channel_mode_get,
    channel_mode_cycle,
    channel_mode_revert,
    channel_get_legend,
    channel_phrase_set,
    channel_phrase_clear,
    channel_phrases,
    channel_event_register,
    channel_event_unregister,
    channel_event_trigger,
)
from .input_map_single import (
    single_handle,
    single_mode_set,
    single_mode_get,
    single_mode_cycle,
    single_mode_revert,
    single_get_legend,
)
from .input_map_parse import (build_legend, mode_entries, with_phrases, phrase_to_set, parse_key, key_options, check_commands,
                              set_default_init_window)
from .input_map_tests import run_tests

mod = Module()

# input_map_scheduler's default. A bare `return None` compiles as an empty
# body, which Talon refuses to run
CRON = None
_talon_path_cache = {}

@mod.action_class
class Actions:
    def input_map_handle(name: str):
        """
        Handle a basic input with no extra data.

        Example:
        ```talon
        parrot(pop):        user.input_map_handle("pop")
        parrot(hiss):       user.input_map_handle("hiss")
        parrot(hiss:stop):  user.input_map_handle("hiss_stop")
        key(f13):           user.input_map_handle("pedal_1")
        ```
        """
        input_map_handle(name)

    def input_map_handle_parrot(name: str, power: float, f0: float, f1: float, f2: float):
        """
        Handle a parrot input with frequency data.

        Example:
        ```talon
        parrot(pop):        user.input_map_handle_parrot("pop", power, f0, f1, f2)
        ```
        """
        input_map_handle(name, power=power, f0=f0, f1=f1, f2=f2)

    def input_map_handle_xy(name: str, x: float, y: float):
        """
        Handle an xy input (gaze, gamepad stick).

        Example:
        ```talon
        face(gaze_xy):           user.input_map_handle_xy("gaze", gaze_x, gaze_y)
        gamepad(left_xy:repeat): user.input_map_handle_xy("left_stick", left_x, left_y)
        ```
        """
        input_map_handle(name, x=x, y=y)

    def input_map_handle_value(name: str, value: float):
        """
        Handle a value change input (face feature, gamepad trigger).

        Example:
        ```talon
        face(dimple_left:change): user.input_map_handle_value("dimple_left", value)
        gamepad(l2:change):       user.input_map_handle_value("l2", value)
        ```
        """
        input_map_handle(name, value=value)

    def input_map_handle_bool(name: str, active: bool):
        """
        Handle a boolean input (active/stop).

        Maps active=True to "name" and active=False to "name_stop".

        Example:
        ```py
        noise.register("hiss", lambda active: actions.user.input_map_handle_bool("hiss", active))
        ```
        """
        input_map_handle(name if active else f"{name}_stop")

    def input_map():
        """
        Define your input map in a ctx here.

        Example:
        ```py
        input_map = {
            "pop":       ("pop", lambda: actions.mouse_click(0)),
            "hiss":      ("hiss", lambda: actions.scroll(1)),
            "hiss_stop": ("hiss", lambda: actions.scroll(-1)),
        }

        # or
        input_map = {
            "default": {
                "pop":       ("pop", lambda: actions.mouse_click(0)),
                "hiss":      ("hiss", lambda: actions.scroll(1)),
                ...
            },
            "other_mode": {
                "pop":       ("pop", lambda: actions.mouse_click(0)),
                "hiss":      ("hiss", lambda: actions.scroll(1)),
                ...
            },

        @ctx.action_class("user")
        class user_actions:
            def input_map():
                return input_map
        ```

        Options:
        ```py
        "input"         - default
        "input input"   - combo results in action
        "input:th_100"  - throttle of 100ms (triggered once every 100ms)
        "input:th"      - default throttle
        "input_stop:db_100" - debounce a stop by 100ms (a start inside the wait cancels it)
        "tut $input"    - variable pattern passed to lambda as argument
        "input:power>10"        - conditional on power value
        "input:x<500:y<500"     - multiple conditions (AND)
        "input:power>10:th_100" - conditional with throttle
        ```
        """
        return {}

    def input_map_mode_set(mode: str):
        """
        Change the current mode. Only applicable for input maps that define
        "default" and other modes.

        Example:
        ```py
        input_map = {
            "default": input_map_default,
            "other": {
                **input_map_default,
                **input_map_other,
            }
        }

        actions.user.input_map_mode_set("other")
        ```
        """
        input_map_mode_set(mode)

    def input_map_mode_cycle() -> str:
        """
        Cycle to the next mode. Only works if you have defined
        multiple modes in your `input_map`. Also returns the
        string value of the next mode.

        ```
        input_map = {
            "default": input_map_default,
            "other": {
                **input_map_default,
                **input_map_other,
            }
        }
        ```
        """
        return input_map_mode_cycle()

    def input_map_mode_get() -> str:
        """
        Get the current mode
        """
        return input_map_mode_get()

    def input_map_mode_revert() -> str:
        """
        Revert to the previous mode.

        Example:
        ```py
        actions.user.input_map_mode_set("combat")
        actions.user.input_map_mode_revert()  # back to previous mode
        ```
        """
        return input_map_mode_revert()

    def input_map_phrase_set(input_name: str, phrase: str):
        """
        Set an input to say a phrase in place of its own binding, in every
        mode, until it's cleared or another map takes over. Its throttle, its
        combos and its chords stay. Its release does nothing meanwhile.

        A phrase you say that isn't a command now changes nothing, and
        `input_map_phrase_refused` says so. One set by code isn't checked.

        Example:
        ```talon
        pop <phrase>: user.input_map_phrase_set("pop", "{phrase}")
        ```
        """
        to_set = phrase_to_set(phrase)
        if to_set is None:
            actions.user.input_map_phrase_refused(input_name, phrase)
        else:
            input_map_phrase_set(input_name, to_set)

    def input_map_phrase_clear(input_name: str = ""):
        """
        An input's own binding again, or every input's when left out.
        """
        input_map_phrase_clear(input_name)

    def input_map_phrases() -> dict[str, str]:
        """
        The inputs set to say a phrase, {input: phrase}.
        """
        return input_map_phrases()

    def input_map_get_legend(
        input_map: dict[str, tuple[str, callable]] = None,
        mode: str = None,
    ) -> dict[str, str]:
        """
        Get the legend for an input map.

        Returns {input: label}. A base with several bindings keeps a readable
        modifier, so "left_up:dur<300" and "left_up:dur>=300" get their own rows.
        Empty labels are filtered out.

        - If input_map not provided, uses current active input_map
        - If mode specified, uses that mode
        """
        phrases = {}
        if not input_map:
            input_map = actions.user.input_map()
            phrases = input_map_phrases()
        return build_legend(with_phrases(mode_entries(input_map, mode,
                                                      lambda: actions.user.input_map_mode_get()), phrases))

    def input_map_event_register(on_input: callable):
        """
        Register input event triggered from input_map
        ```py
        def on_input(event):
            print(event.input, event.label)
        actions.user.input_map_event_register(on_input)
        ```
        """
        input_map_event_register(on_input)

    def input_map_event_unregister(on_input: callable):
        """
        Unregister event set by actions.user.input_map_event_register
        """
        input_map_event_unregister(on_input)

    def input_map_get(mode: str = None) -> dict:
        """
        Get the input map dict for the current or specified mode.

        Example:
        ```py
        current_map = actions.user.input_map_get()
        specific_mode_map = actions.user.input_map_get("combat")
        ```
        """
        return input_map_get(mode)

    def input_map_reset():
        """
        Reset cached input map so the next handle call re-reads fresh.

        Useful when the input map may have changed while inactive
        (e.g. code edits between game sessions).

        Example:
        ```py
        actions.user.input_map_reset()
        ```
        """
        input_map_reset()

    def input_map_key_parse(key: str) -> dict:
        """
        Parse an input map key into its inputs, release suffix, 'a + b'
        chord and ':' modifiers.

        Example:
        ```py
        actions.user.input_map_key_parse("pop:power>10:th")
        # {"key": "pop:power>10:th", "base": "pop", "inputs": ["pop"],
        #  "release_suffix": "", "release_of": "", "variables": [], "chord": None,
        #  "modifiers": [
        #      {"id": "condition", "text": "power>10", "value": ["power", ">", 10.0]},
        #      {"id": "th", "text": "th", "value": None, "ms": 100}],
        #  "error": ""}
        ```
        A modifier's id is a Type: input_map.modifier, or "" if unknown.
        error is why the key can't work on its own, or "". Rules across
        keys are input_map_check's.
        """
        return parse_key(key, settings.get("user.input_map_init_window"))

    def input_map_key_options(key: str) -> dict:
        """
        What can still go on a key, by the checks a map loads with.

        Example:
        ```py
        actions.user.input_map_key_options("hiss_stop")
        # {"modifiers": ["db", "init", "condition", "else"],
        #  "conditions": {"dur": {"operators": [">", "<", ">=", "<=", "==", "!="], "whole": True}, ...}}
        ```
        modifiers are Type: input_map.modifier ids, conditions are keyed by
        Type: input_map.condition_variable. Empty for a combo, a variable key,
        a chord, or a key that is already bad.
        """
        return key_options(key)

    def input_map_check(input_map: dict) -> dict:
        """
        Every key in a map that can't work, and why, without loading it.
        Takes one mode's map.

        Example:
        ```py
        actions.user.input_map_check({"pop": ..., "pop:else": ..., "pop:power>10": ...})
        # {"pop": "'pop' and 'pop:else' are both fallbacks, so only one could fire. Keep one."}
        ```
        """
        set_default_init_window(settings.get("user.input_map_init_window"))
        return check_commands(input_map)[1]

    def input_map_event_simulate(
        input: str = "",
        label: str = "",
        mode: str = None,
        channel: str = None,
        event_type: str = "input",
    ):
        """
        Send listeners an event as if the input fired, without running its
        binding. For previews.

        Args:
            input: The input as events name it, e.g. "pop" or "hiss_stop"
            label: The binding's label
            mode: The mode the event says. Defaults to the current mode
            channel: A channel's listeners instead of the global ones,
                whether the channel is registered or not
            event_type: "input", "mode_change" or "phrase_change". Type: input_map.event_type

        Example:
        ```py
        actions.user.input_map_event_simulate("pop", "jump")
        ```
        """
        if event_type not in EVENT_TYPES:
            raise ValueError(f"event_type must be one of {list(EVENT_TYPES)}, not {event_type!r}")
        if mode is None:
            try:
                mode = channel_mode_get(channel) if channel else input_map_mode_get()
            except ValueError:
                mode = ""
        event = InputMapEvent(type=event_type, mode=mode or "", input=input, label=label)
        if channel:
            channel_event_trigger(channel, event)
        else:
            input_map_event_trigger(event)

    def input_map_run(job: object, source: str):
        """
        Run one of input-map's jobs: `job()` takes no arguments. `source` is
        "input" for a handle call: the job looks up what fires under
        input-map's lock, then runs those bindings outside it, the input
        timed when it was handed over. "timer" for a delayed fire of
        input-map's own, a combo's, a debounce's, a hold stage's: its
        lookup ran when its scheduler ran it, and the job runs the bindings
        it fired. The
        default runs it here. A package
        overrides this to run jobs on threads of its own, keeping each
        source's jobs in order.
        """
        input_map_run(job, source)

    def input_map_run_event(call: object):
        """
        Tell listeners about an input or a mode change: `call()` takes no
        arguments. Handed over as the input is recognized, before its
        binding runs. The default runs it on cron, so a slow listener never
        holds a binding. A package overrides this to run listeners on a
        thread of its own, in order.
        """
        input_map_run_event(call)

    def input_map_scheduler() -> object:
        """
        What runs input-map's delayed fires, None for Talon's cron. A package
        with a clock of its own overrides it: after(ms, fn) gives a job,
        cancel(job). fn may run on any thread.
        """
        return CRON

    def input_map_run_phrase(phrase: str):
        """
        Say the phrase an input is set to (`input_map_phrase_set`). A package
        that runs bindings its own way overrides this.
        """
        actions.mimic(phrase)

    def input_map_phrase_refused(input_name: str, phrase: str, channel: str = ""):
        """
        Say that an input kept what it had, as the phrase said for it isn't a
        command. `channel` is "" for the main input map. A package that shows
        this its own way overrides it.
        """
        actions.app.notify(f'"{phrase}" isn\'t a command, so {input_name} didn\'t change')

    def input_map_run_coroutine(coroutine: object):
        """
        Run a binding's coroutine, from an `async def`. A package that runs
        async bindings overrides this. The default prints and closes it.
        """
        input_map_run_coroutine(coroutine)

    # Channel-based input map actions

    def input_map_channel_register(channel: str, input_map: dict, mode: str = None):
        """
        Register an input map under a channel name, in place of one already
        registered there. It starts in `mode` when it has it, else in its
        first mode.

        Example:
        ```py
        my_input_map = {
            "pop": ("click", lambda: actions.mouse_click(0)),
        }
        actions.user.input_map_channel_register("navigation", my_input_map)
        ```
        """
        channel_register(channel, input_map, mode)

    def input_map_channel_unregister(channel: str):
        """
        Remove a channel from the registry. Its pending combos, holds and
        debounces never fire.
        """
        channel_unregister(channel)

    def input_map_channel_handler(channel: str) -> object:
        """
        A plain callable that handles an input on a channel, for code that
        calls it often: fetched once, each input skips an action call.
        `handler(name, power=None, f0=None, f1=None, f2=None, x=None, y=None, value=None)`.
        It finds the channel at each call, so it can be fetched before the
        channel is registered and holds across a register in its place.

        Example:
        ```py
        handle = actions.user.input_map_channel_handler("navigation")
        handle("pop")
        handle("pop", power, f0, f1, f2)
        ```
        """
        return channel_handler(channel)

    def input_map_channel_list() -> list[str]:
        """
        Return list of registered channel names.
        """
        return channel_list()

    def input_map_channel_get(channel: str, mode: str = None) -> dict:
        """
        Get input map dict for a channel/mode.
        """
        return channel_get(channel, mode)

    def input_map_channel_handle(channel: str, input_name: str):
        """
        Handle a basic input for a specific channel.

        Example:
        ```talon
        parrot(pop): user.input_map_channel_handle("navigation", "pop")
        ```
        """
        channel_handle(channel, input_name)

    def input_map_channel_handle_parrot(channel: str, input_name: str, power: float, f0: float, f1: float, f2: float):
        """
        Handle a parrot input with frequency data for a specific channel.

        Example:
        ```talon
        parrot(pop): user.input_map_channel_handle_parrot("combat", "pop", power, f0, f1, f2)
        ```
        """
        channel_handle(channel, input_name, power=power, f0=f0, f1=f1, f2=f2)

    def input_map_channel_handle_xy(channel: str, input_name: str, x: float, y: float):
        """
        Handle an xy input for a specific channel.

        Example:
        ```talon
        face(gaze_xy): user.input_map_channel_handle_xy("navigation", "gaze", gaze_x, gaze_y)
        ```
        """
        channel_handle(channel, input_name, x=x, y=y)

    def input_map_channel_handle_value(channel: str, input_name: str, value: float):
        """
        Handle a value change input for a specific channel.

        Example:
        ```talon
        face(dimple_left:change): user.input_map_channel_handle_value("combat", "dimple_left", value)
        ```
        """
        channel_handle(channel, input_name, value=value)

    def input_map_channel_handle_bool(channel: str, input_name: str, active: bool):
        """
        Handle a boolean input for a specific channel.

        Maps active=True to "name" and active=False to "name_stop".

        Example:
        ```py
        noise.register("hiss", lambda active: actions.user.input_map_channel_handle_bool("navigation", "hiss", active))
        ```
        """
        channel_handle(channel, input_name if active else f"{input_name}_stop")

    def input_map_channel_mode_set(channel: str, mode: str):
        """
        Set the mode for a specific channel.
        """
        channel_mode_set(channel, mode)

    def input_map_channel_mode_get(channel: str) -> str:
        """
        Get the current mode for a specific channel.
        """
        return channel_mode_get(channel)

    def input_map_channel_mode_cycle(channel: str) -> str:
        """
        Cycle to the next mode for a specific channel.
        """
        return channel_mode_cycle(channel)

    def input_map_channel_mode_revert(channel: str) -> str:
        """
        Revert to the previous mode for a specific channel.

        Example:
        ```py
        actions.user.input_map_channel_mode_set("combat", "defensive")
        actions.user.input_map_channel_mode_revert("combat")  # back to previous
        ```
        """
        return channel_mode_revert(channel)

    def input_map_channel_phrase_set(channel: str, input_name: str, phrase: str):
        """
        Set a channel's input to say a phrase in place of its own binding, in
        every mode, until it's cleared or the channel unregistered. Its
        throttle, its combos and its chords stay. Its release does nothing
        meanwhile. A phrase you say that isn't a command changes nothing, as
        in `input_map_phrase_set`.
        """
        to_set = phrase_to_set(phrase)
        if to_set is None:
            actions.user.input_map_phrase_refused(input_name, phrase, channel)
        else:
            channel_phrase_set(channel, input_name, to_set)

    def input_map_channel_phrase_clear(channel: str, input_name: str = ""):
        """
        An input's own binding again, or every input's when left out.
        """
        channel_phrase_clear(channel, input_name)

    def input_map_channel_phrases(channel: str) -> dict[str, str]:
        """
        The channel's inputs set to say a phrase, {input: phrase}.
        """
        return channel_phrases(channel)

    def input_map_channel_get_legend(channel: str, mode: str = None) -> dict[str, str]:
        """
        Get the legend for a channel's input map.

        Returns {input: label} with modifiers stripped and empty entries filtered.
        """
        return channel_get_legend(channel, mode)

    def input_map_channel_event_register(channel: str, on_input: callable):
        """
        Register an event callback for a specific channel.

        Example:
        ```py
        def on_input(event):
            print(f"Channel input: {event.input} -> {event.label}")
        actions.user.input_map_channel_event_register("combat", on_input)
        ```
        """
        channel_event_register(channel, on_input)

    def input_map_channel_event_unregister(channel: str, on_input: callable):
        """
        Unregister an event callback for a specific channel.
        """
        channel_event_unregister(channel, on_input)

    # Single input map actions

    def input_map_single(name: str, map: dict):
        """
        Handle a basic single input.

        Example:
        ```talon
        noise(pop): user.input_map_single("pop", pop_map)
        ```
        """
        single_handle(name, map)

    def input_map_single_parrot(name: str, map: dict, power: float, f0: float, f1: float, f2: float):
        """
        Handle a parrot single input with frequency data.

        Example:
        ```talon
        parrot(pop): user.input_map_single_parrot("pop", pop_map, power, f0, f1, f2)
        ```
        """
        single_handle(name, map, power=power, f0=f0, f1=f1, f2=f2)

    def input_map_single_xy(name: str, map: dict, x: float, y: float):
        """
        Handle an xy single input.

        Example:
        ```talon
        face(gaze_xy): user.input_map_single_xy("gaze", gaze_map, gaze_x, gaze_y)
        ```
        """
        single_handle(name, map, x=x, y=y)

    def input_map_single_value(name: str, map: dict, value: float):
        """
        Handle a value change single input.

        Example:
        ```talon
        face(dimple_left:change): user.input_map_single_value("dimple", dimple_map, value)
        ```
        """
        single_handle(name, map, value=value)

    def input_map_single_bool(name: str, map: dict, active: bool):
        """
        Handle a boolean single input.

        Maps active=True to "name" and active=False to "name_stop".

        Example:
        ```py
        noise.register("hiss", lambda active: actions.user.input_map_single_bool("hiss", hiss_map, active))
        ```
        """
        single_handle(name if active else f"{name}_stop", map)

    def input_map_single_mode_set(name: str, mode: str, map: dict = None):
        """
        Set the mode for a single input. Optionally pass map to auto-register.
        """
        single_mode_set(name, mode, map)

    def input_map_single_mode_get(name: str) -> str:
        """
        Get the current mode for a single input.
        """
        return single_mode_get(name)

    def input_map_single_mode_cycle(name: str) -> str:
        """
        Cycle to the next mode for a single input.
        """
        return single_mode_cycle(name)

    def input_map_single_mode_revert(name: str) -> str:
        """
        Revert to the previous mode for a single input.
        """
        return single_mode_revert(name)

    def input_map_single_get_legend(name: str, map: dict, mode: str = None) -> dict[str, str]:
        """
        Get the legend for a single input map.

        Returns {input: label} with modifiers stripped and empty entries filtered.
        """
        return single_get_legend(name, map, mode)

    def input_map_get_talon_commands(talon_path: str) -> dict[str, str]:
        """
        Get voice commands from a .talon file via the registry.

        Returns {voice_command: action_code} preserving file order.

        ```py
        cmds = actions.user.input_map_get_talon_commands("talon-game-sheepy/sheepy_game.talon")
        # {"jump": 'user.gamekit_gamepad_button_tap("a")', "stop": "user.gamekit_stop_all()", ...}
        ```
        """
        if not talon_path.endswith(".talon"):
            raise ValueError(f"Expected a .talon file path, got: {talon_path}")
        suffix = talon_path.replace("/", ".")
        for ctx_name, ctx in registry.contexts.items():
            if ctx_name.endswith(suffix):
                return {
                    cmd.rule.rule: cmd.script.code
                    for cmd in ctx.commands.values()
                }
        return {}

    def input_map_get_talon_commands_grouped(talon_path: str) -> dict[str, list[str]]:
        """
        Get voice commands from a .talon file grouped by comment sections.

        Returns {section_title: [voice_commands]} using `# Section` comments
        as group headers. Commands before any comment go under "commands".

        ```py
        cmds = actions.user.input_map_get_talon_commands_grouped("talon-game-hi-fi-rush/hi_fi_rush_game.talon")
        # {"WASD": ["go", "back", ...], "Combat": ["hit", "strong", ...]}
        ```
        """
        import os, glob as _glob
        if not talon_path.endswith(".talon"):
            raise ValueError(f"talon_path must end with '.talon', got: '{talon_path}'")
        file_path = _talon_path_cache.get(talon_path)
        if not file_path:
            user_dir = actions.path.talon_user()
            pattern = os.path.join(user_dir, "**", talon_path.replace("/", os.sep))
            matches = _glob.glob(pattern, recursive=True)
            if not matches:
                raise ValueError(f"Could not find talon file: {talon_path}")
            file_path = matches[0]
            _talon_path_cache[talon_path] = file_path
        groups = {}
        current_section = "commands"
        past_header = False
        with open(file_path, "r") as f:
            for line in f:
                if not past_header:
                    if line.strip() == "-":
                        past_header = True
                    continue
                if line[0:1] in (" ", "\t"):
                    continue
                line = line.strip()
                if line.startswith("# "):
                    current_section = line[2:].strip()
                    continue
                if line.startswith("settings()") or not line or line.startswith("#"):
                    continue
                voice = line.split(":")[0].strip()
                if voice:
                    groups.setdefault(current_section, []).append(voice)
        return groups

    def input_map_tests():
        """
        Run this directly in talon REPL: `actions.user.input_map_tests()`
        """
        run_tests()
