"""
Core InputMap class and runtime execution logic (hot path).
"""
import time
from dataclasses import dataclass
from talon import Module, actions, cron, settings


EVENT_TYPES = {
    "input": "An input fired its binding.",
    "mode_change": "A mode set, cycled or reverted to, or a new map's first mode as it's set up. Empty for a map without modes.",
    "phrase_change": "An input set to say a phrase, or back to its own binding: the legend changed.",
}


@dataclass(slots=True)
class InputMapEvent:
    """Event fired when an input map action is triggered or mode changes."""
    type: str        # one of EVENT_TYPES
    mode: str        # current mode name
    input: str = ""  # input key (e.g. "pop", "hiss")
    label: str = ""  # action label (e.g. "jump", "stop")
from .input_map_parse import (
    categorize_commands,
    with_phrases,
    match_variable_pattern,
    execute_variable_action,
    evaluate_conditions,
    set_default_init_window,
    MODE_AGE,
    RELEASE_SUFFIXES,
    state_lock,
    same_callback,
    notify,
    locked,
    fire,
    run_event,
    run_job,
    after,
    cancel,
    now,
)

mod = Module()

_REGION_ELSE = -1

event_subscribers = []

# InputMap's tables, by what `categorize_commands` calls each
_TABLES = {
    "immediate_commands": "immediate_commands",
    "delayed_commands": "delayed_commands",
    "immediate_variable_patterns": "immediate_variable_patterns",
    "delayed_variable_patterns": "delayed_variable_patterns",
    "has_variables": "has_variables",
    "immediate_conditional": "immediate_conditional",
    "delayed_conditional": "delayed_conditional",
    "has_conditions": "has_conditions",
    "_edge_triggered_bases": "edge_triggered_bases",
    "_edge_else_actions": "edge_else_actions",
    "has_edge_triggered": "has_edge_triggered",
    "base_inputs": "base_input_set",
    "base_pairs": "base_pairs",
    "throttle_ms": "throttle_ms",
    "chord_commands": "chord_commands",
    "has_chords": "has_chords",
    "has_dur": "has_dur",
    "hold_stages": "hold_stages",
    "_hold_stop_debounced": "hold_stop_debounced",
    "_init_starts": "init_starts",
    "_init_stops": "init_stops",
    "_release_of": "release_of",
    "has_mode_age": "has_mode_age",
}

_after = after
_cancel = cancel

def _under_lock(method):
    def run(*args, **kwargs):
        with state_lock:
            return method(*args, **kwargs)
    run.__name__, run.__doc__ = method.__name__, method.__doc__
    return run

class InputMap():
    def __init__(self, input_map: dict = None, event_trigger: callable = None):
        self.input_map_user_ref = None
        self.current_mode = None
        self.previous_mode = None
        self.immediate_commands = {}
        self.delayed_commands = {}
        self.immediate_variable_patterns = {}
        self.delayed_variable_patterns = {}
        self.has_variables = False
        self.immediate_conditional = {}
        self.delayed_conditional = {}
        self.has_conditions = False
        self._context = {}
        self._edge_triggered_bases = set()
        self._edge_else_actions = {}
        self._active_region = {}
        self.has_edge_triggered = False
        self.base_pairs = set()
        self._edge_debounce_jobs = {}
        self.edge_debounce_ms = 0
        self.chord_commands = {}
        self.has_chords = False
        self._held_inputs = {}
        self.has_dur = False
        self._start_timestamps = {}
        self.has_mode_age = False
        self._mode_entered_at = now()
        self.hold_stages = {}
        self._hold_stop_debounced = set()
        self._holds = {}
        self._init_starts = {}
        self._init_stops = set()
        self._started_in_init = {}
        self._release_of = {}
        self.combo_chain = ""
        self.combo_job = None
        self.base_inputs = None
        self.pending_combo = None
        self.combo_window = "300ms"
        self.throttle_ms = {}
        self.combo_tail_throttle_ms = 90
        self._combo_tail = None
        self._combo_tail_job = None
        self._mode_cache = {}
        self._throttle_busy = {}
        self._debounce_busy = {}
        self._event_trigger = event_trigger
        self.closed = False
        # {input: phrase}. Built into the tables, so inputs never check it
        self.phrases = {}
        if input_map is not None:
            self.setup(input_map)

    def _trigger_event(self, input: str, label: str):
        """Trigger event using custom callback if provided, otherwise use global.
        Fired as the input is recognized, before its binding. Listeners hear it
        once the lookup lets go of the lock, through `input_map_run_event`."""
        event = InputMapEvent(
            type="input",
            mode=self.current_mode,
            input=input,
            label=label,
        )
        trigger = self._event_trigger or input_map_event_trigger
        fire(lambda: run_event(lambda: trigger(event)))

    def _hold_start(self, base: str) -> bool:
        """A start of an input with 'dur>=N' stages. Starts while already held,
        or inside a debounced stop's wait, are the same hold. True when the
        start only cancelled a pending stop, so nothing else should fire."""
        for suffix in RELEASE_SUFFIXES:
            job = self._debounce_busy.get(f"{base}{suffix}")
            if job:
                _cancel(job)
                self._debounce_busy[f"{base}{suffix}"] = False
                return True
        if base in self._holds:
            return False
        hold = {"fired": False, "jobs": []}
        self._holds[base] = hold
        if self.has_dur:
            self._start_timestamps[base] = now()
        for ms, conditions, action in self.hold_stages[base]:
            # Other conditions on a stage read the start's context
            if conditions and not evaluate_conditions(conditions, self._context):
                continue
            hold["jobs"].append(_after(f"{ms}ms", lambda action=action: self._hold_stage(base, hold, action)))
        return False

    def _hold_stage(self, base: str, hold: dict, action: tuple):
        if self._holds.get(base) is not hold:
            return
        hold["fired"] = True
        self._trigger_event(base, action[0])
        action[1]()

    def _end_hold(self, base: str) -> bool:
        """End the hold. True if a stage fired, so its stop should."""
        hold = self._holds.pop(base, None)
        if not hold:
            return False
        for job in hold["jobs"]:
            _cancel(job)
        return hold["fired"]

    def _hold_gate(self, base: str, fn):
        """A debounced stop of a hold: ends it when the wait is over."""
        def gated():
            if self._end_hold(base):
                fn()
        return gated

    @_under_lock
    def setup_mode(self, mode):
        if mode:
            if mode == self.current_mode:
                return
            else:
                input_map = self.input_map_user_ref[mode]
        else:
            input_map = self.input_map_user_ref
        if self.combo_job:
            _cancel(self.combo_job)
            self.combo_job = None
        if self.current_mode is not None:
            self.previous_mode = self.current_mode
        self.current_mode = mode
        self._mode_entered_at = now()
        self.combo_chain = ""
        self.pending_combo = None

        if mode in self._mode_cache:
            cached = self._mode_cache[mode]
            self.immediate_commands = cached["immediate_commands"]
            self.delayed_commands = cached["delayed_commands"]
            self.immediate_variable_patterns = cached["immediate_variable_patterns"]
            self.delayed_variable_patterns = cached["delayed_variable_patterns"]
            self.has_variables = cached["has_variables"]
            self.immediate_conditional = cached["immediate_conditional"]
            self.delayed_conditional = cached["delayed_conditional"]
            self.has_conditions = cached["has_conditions"]
            self._edge_triggered_bases = cached["edge_triggered_bases"]
            self._edge_else_actions = cached["edge_else_actions"]
            self.has_edge_triggered = cached["has_edge_triggered"]
            self._active_region = {}
            self.base_inputs = cached["base_input_set"]
            self.base_pairs = cached["base_pairs"]
            self.throttle_ms = cached["throttle_ms"]
            self.chord_commands = cached["chord_commands"]
            self.has_chords = cached["has_chords"]
            self.has_dur = cached["has_dur"]
            self.hold_stages = cached["hold_stages"]
            self._hold_stop_debounced = cached["hold_stop_debounced"]
            self._init_starts = cached["init_starts"]
            self._init_stops = cached["init_stops"]
            self._release_of = cached["release_of"]
            self._holds = {}
            self._started_in_init = {}
            self.has_mode_age = cached["has_mode_age"]
            self._held_inputs = {}
            self._start_timestamps = {}
            self.edge_debounce_ms = settings.get("user.input_map_edge_debounce_ms", 0)
            for job in self._edge_debounce_jobs.values():
                _cancel(job)
            self._edge_debounce_jobs = {}
            combo_window = settings.get("user.input_map_combo_window", 300)
            self.combo_window = f"{combo_window}ms"
            self.combo_tail_throttle_ms = settings.get("user.input_map_combo_tail_throttle_ms", 90)
            return

        commands = input_map.get("commands", {}) if "commands" in input_map else input_map
        if self.phrases:
            commands = with_phrases(commands, self.phrases)

        set_default_init_window(settings.get("user.input_map_init_window", 300))
        categorized = categorize_commands(commands, self._throttle_busy, self._debounce_busy, context_ref=self._context, hold_gate=self._hold_gate)
        self.immediate_commands = categorized["immediate_commands"]
        self.delayed_commands = categorized["delayed_commands"]
        self.immediate_variable_patterns = categorized["immediate_variable_patterns"]
        self.delayed_variable_patterns = categorized["delayed_variable_patterns"]
        self.has_variables = categorized["has_variables"]
        self.immediate_conditional = categorized["immediate_conditional"]
        self.delayed_conditional = categorized["delayed_conditional"]
        self.has_conditions = categorized["has_conditions"]
        self._edge_triggered_bases = categorized["edge_triggered_bases"]
        self._edge_else_actions = categorized["edge_else_actions"]
        self.has_edge_triggered = categorized["has_edge_triggered"]
        self._active_region = {}
        self.base_inputs = categorized["base_input_set"]
        self.base_pairs = categorized["base_pairs"]
        self.throttle_ms = categorized["throttle_ms"]
        self.chord_commands = categorized["chord_commands"]
        self.has_chords = categorized["has_chords"]
        self.has_dur = categorized["has_dur"]
        self.hold_stages = categorized["hold_stages"]
        self._hold_stop_debounced = categorized["hold_stop_debounced"]
        self._init_starts = categorized["init_starts"]
        self._init_stops = categorized["init_stops"]
        self._release_of = categorized["release_of"]
        self._holds = {}
        self._started_in_init = {}
        self.has_mode_age = categorized["has_mode_age"]
        self._held_inputs = {}
        self._start_timestamps = {}
        self.edge_debounce_ms = settings.get("user.input_map_edge_debounce_ms", 0)
        for job in self._edge_debounce_jobs.values():
            _cancel(job)
        self._edge_debounce_jobs = {}

        self._mode_cache[mode] = categorized

        combo_window = settings.get("user.input_map_combo_window", 300)
        self.combo_window = f"{combo_window}ms"
        self.combo_tail_throttle_ms = settings.get("user.input_map_combo_tail_throttle_ms", 90)

    @_under_lock
    def set_phrases(self, phrases: dict):
        """Rebuilds the mode's tables. Waiting combos, throttles and other
        inputs' holds go on."""
        for name in {*phrases, *self.phrases}:
            self._end_hold(name)
        self.phrases = dict(phrases)
        self._mode_cache = {}
        mode = self.current_mode
        commands = self.input_map_user_ref[mode] if mode else self.input_map_user_ref
        commands = with_phrases(commands.get("commands", commands), self.phrases)
        made = categorize_commands(commands, self._throttle_busy, self._debounce_busy, context_ref=self._context, hold_gate=self._hold_gate)
        for attr, key in _TABLES.items():
            setattr(self, attr, made[key])
        self._mode_cache[mode] = made

    @_under_lock
    def setup(self, input_map, mode: str = None, phrases: dict = None):
        """`input_map` set up in `mode` when it has it, else "default", else
        its first mode"""
        self.phrases = dict(phrases or {})
        self.input_map_user_ref = input_map
        self._mode_cache = {}
        self.current_mode = None
        if mode and isinstance(input_map.get(mode), dict):
            self.setup_mode(mode)
        elif "default" in input_map:
            self.setup_mode("default")
        else:
            first_key = next(iter(input_map), None)
            if first_key and isinstance(input_map[first_key], dict):
                self.setup_mode(first_key)
            else:
                self.setup_mode(None)

    @_under_lock
    def close(self):
        """Its pending timers cancelled: combo window, hold stages, debounces,
        edge debounces, combo tail. An input still queued for it does nothing."""
        self.closed = True
        _cancel(self.combo_job)
        _cancel(self._combo_tail_job)
        self.combo_job = self._combo_tail_job = self._combo_tail = None
        self.combo_chain = ""
        self.pending_combo = None
        for hold in self._holds.values():
            for job in hold["jobs"]:
                _cancel(job)
        self._holds = {}
        for job in self._edge_debounce_jobs.values():
            _cancel(job)
        self._edge_debounce_jobs = {}
        for key, job in self._debounce_busy.items():
            if job:
                _cancel(job)
                self._debounce_busy[key] = False

    def _delayed_combo_execute(self):
        if self.combo_job:
            _cancel(self.combo_job)
            self.combo_job = None
        if not self.pending_combo:
            self.combo_chain = ""
            self.pending_combo = None
            return
        # Store pending_combo locally to avoid race condition if action() triggers another event
        pending = self.pending_combo
        self.combo_chain = ""
        self.pending_combo = None
        if self._try_chord_dispatch(pending):
            return
        # Try conditional first, fall through to unconditional
        if self.has_conditions and self._dispatch_conditional(pending, self.delayed_conditional):
            return
        # A ":now" prefix fired on arrival: its window closing fires nothing
        if pending not in self.delayed_commands or pending in self.immediate_commands:
            return
        action_tuple = self.delayed_commands[pending]
        command = action_tuple[0]
        action_func = action_tuple[1]
        throttled = self._throttle_busy.get(pending)
        if not throttled:
            self._trigger_event(pending, command)
        action_func()

    def _delayed_potential_combo(self):
        if self.combo_job:
            _cancel(self.combo_job)
            self.combo_job = None

        # maybe needed for variable patterns
        # if self.combo_chain and self.combo_chain in self.immediate_commands:
        #     action = self.immediate_commands[self.combo_chain][1]
        #     throttled = self._throttle_busy.get(self.combo_chain)
        #     action()
        #     if not throttled:
        #         command = self.immediate_commands[self.combo_chain][0]
        #         input_map_event_trigger(self.combo_chain, command)

        self.combo_chain = ""
        self.pending_combo = None

    def _try_conditional(self, input_chain: str, conditional_dict: dict) -> bool:
        """Try conditional entries for input_chain. First match wins. Returns True if matched."""
        entries = conditional_dict.get(input_chain)
        if not entries:
            return False
        for conditions, action_tuple in entries:
            if evaluate_conditions(conditions, self._context):
                command = action_tuple[0]
                action_func = action_tuple[1]
                throttled = self._throttle_busy.get(input_chain)
                if not throttled:
                    self._trigger_event(input_chain, command)
                action_func()
                return True
        return False

    def _try_conditional_edge(self, input_chain: str, conditional_dict: dict) -> bool:
        """Edge-triggered conditional: only fire when the active region changes."""
        entries = conditional_dict.get(input_chain)
        if entries is None:
            entries = []

        new_region = None
        matched_action = None
        for idx, (conditions, action_tuple) in enumerate(entries):
            if evaluate_conditions(conditions, self._context):
                new_region = idx
                matched_action = action_tuple
                break

        if new_region is None:
            if input_chain in self._edge_else_actions:
                new_region = _REGION_ELSE
                matched_action = self._edge_else_actions[input_chain]
            else:
                return False

        prev_region = self._active_region.get(input_chain)
        if new_region == prev_region:
            return True  # Consumed but suppressed (same region)

        if self.edge_debounce_ms > 0:
            # Cancel any pending debounce for this input_chain
            pending_job = self._edge_debounce_jobs.get(input_chain)
            if pending_job:
                _cancel(pending_job)

            def _apply_transition(chain=input_chain, region=new_region, action=matched_action):
                self._edge_debounce_jobs.pop(chain, None)
                # Re-check: region may have been superseded by a newer debounce
                self._active_region[chain] = region
                command = action[0]
                action_func = action[1]
                throttled = self._throttle_busy.get(chain)
                if not throttled:
                    self._trigger_event(chain, command)
                action_func()

            self._edge_debounce_jobs[input_chain] = _after(
                f"{self.edge_debounce_ms}ms", _apply_transition
            )
            return True

        self._active_region[input_chain] = new_region
        command = matched_action[0]
        action_func = matched_action[1]
        throttled = self._throttle_busy.get(input_chain)
        if not throttled:
            self._trigger_event(input_chain, command)
        action_func()
        return True

    def _dispatch_conditional(self, input_chain: str, conditional_dict: dict) -> bool:
        if self.has_edge_triggered and input_chain in self._edge_triggered_bases:
            return self._try_conditional_edge(input_chain, conditional_dict)
        return self._try_conditional(input_chain, conditional_dict)

    def _is_modifier_active(self, chord_name: str) -> bool:
        """Check if a chord input is currently active (held or in a non-else region)."""
        if chord_name in self._held_inputs:
            return self._held_inputs[chord_name]
        if self.has_edge_triggered and chord_name in self._edge_triggered_bases:
            region = self._active_region.get(chord_name)
            return region is not None and region != _REGION_ELSE
        return False

    def _try_chord_dispatch(self, input_chain: str) -> bool:
        """Try to dispatch via cross-input chord. Returns True if handled."""
        if not self.has_chords:
            return False
        mod_entries = self.chord_commands.get(input_chain)
        if not mod_entries:
            return False
        for mod_name, conditions, action_tuple in mod_entries:
            if self._is_modifier_active(mod_name):
                if conditions is not None:
                    if self.has_edge_triggered and mod_name in self._edge_triggered_bases:
                        if not self._chord_matches_active_region(mod_name, conditions):
                            continue
                    elif not evaluate_conditions(conditions, self._context):
                        continue
                command = action_tuple[0]
                action_func = action_tuple[1]
                throttled = self._throttle_busy.get(input_chain)
                if not throttled:
                    self._trigger_event(input_chain, command)
                action_func()
                return True
        return False

    def _chord_matches_active_region(self, mod_name: str, conditions: list) -> bool:
        """Check if chord conditions match the currently active edge-triggered region."""
        active_idx = self._active_region.get(mod_name)
        if active_idx is None or active_idx == _REGION_ELSE:
            return False
        cond_entries = self.immediate_conditional.get(mod_name) or self.delayed_conditional.get(mod_name, [])
        if active_idx >= len(cond_entries):
            return False
        region_conds = cond_entries[active_idx][0]
        return frozenset(conditions) == frozenset(region_conds)

    def _try_variable_patterns(self, input_chain: str, pattern_dict: dict) -> bool:
        for pattern, action in pattern_dict.items():
            variables = match_variable_pattern(input_chain, pattern)
            if variables is not None:
                self._trigger_event(pattern, action[0])
                execute_variable_action(action, variables)
                return True
        return False

    def _prepare_delayed_command(self):
        self.pending_combo = self.combo_chain
        self.combo_job = _after(self.combo_window, self._delayed_combo_execute)

    def _execute_delayed_variable_command(self):
        self.pending_combo = self.combo_chain
        self.combo_job = _after(self.combo_window, self._delayed_combo_execute_variable)

    def _delayed_combo_execute_variable(self):
        if self.combo_job:
            _cancel(self.combo_job)
            self.combo_job = None
        # Try to match the pending combo against delayed variable patterns
        matched = self._try_variable_patterns(self.pending_combo, self.delayed_variable_patterns)
        self.combo_chain = ""
        self.pending_combo = None

    def _execute_immediate_command(self, input_name: str, clear_chain: bool = True):
        combo_chain = self.combo_chain
        action_tuple = self.immediate_commands[combo_chain]
        command = action_tuple[0]
        action_func = action_tuple[1]
        try:
            throttled = self._throttle_busy.get(input_name)
            if not throttled:
                self._trigger_event(combo_chain, command)
            action_func()
            self._hold_back_combo_tail(combo_chain, input_name)
        finally:
            if clear_chain:
                self.combo_chain = ""
                self.pending_combo = None

    def _hold_back_combo_tail(self, chain: str, input_name: str):
        """A combo fired on `chain`. Its last input, `input_name`, is ignored
        for user.input_map_combo_tail_throttle_ms, or for its own throttle if
        longer. So a noise that wobbles as it ends doesn't fire again on its own."""
        if " " not in chain:
            return
        if self._combo_tail_job:
            _cancel(self._combo_tail_job)
        self._combo_tail = self._combo_tail_job = None
        ms = max(self.combo_tail_throttle_ms, self.throttle_ms.get(input_name, 0))
        if ms <= 0:
            return

        def release():
            self._combo_tail = self._combo_tail_job = None
        # Scheduled first: a release that can't be scheduled never leaves it held back
        self._combo_tail_job = _after(ms, release, fires_bindings=False)
        self._combo_tail = input_name

    def _execute_immediate_variable_pattern(self):
        self.combo_chain = ""
        self.pending_combo = None

    def _execute_single_immediate_command(self, input: str):
        if self.pending_combo:
            self._delayed_combo_execute()
            fire(lambda: actions.sleep("20ms"))
        action_tuple = self.immediate_commands[input]
        command = action_tuple[0]
        action_func = action_tuple[1]
        throttled = self._throttle_busy.get(input)
        # Clear state before executing to prevent race conditions with rapid input
        self.combo_chain = ""
        self.pending_combo = None
        if not throttled:
            self._trigger_event(input, command)
        action_func()

    def _could_be_variable_pattern_start(self, combo_chain: str) -> bool:
        """Check if the current combo chain could be the start of a variable pattern"""
        if not self.has_variables:
            return False

        # Check immediate variable patterns
        for pattern in self.immediate_variable_patterns.keys():
            pattern_parts = pattern.split()
            combo_parts = combo_chain.split()

            # If we have fewer parts than the pattern and they match so far, it could be a start
            if len(combo_parts) < len(pattern_parts):
                matches_so_far = True
                for i, combo_part in enumerate(combo_parts):
                    pattern_part = pattern_parts[i]
                    if not pattern_part.startswith('$') and pattern_part != combo_part:
                        matches_so_far = False
                        break
                if matches_so_far:
                    return True

        # Check delayed variable patterns
        for pattern in self.delayed_variable_patterns.keys():
            pattern_parts = pattern.split()
            combo_parts = combo_chain.split()

            # If we have fewer parts than the pattern and they match so far, it could be a start
            if len(combo_parts) < len(pattern_parts):
                matches_so_far = True
                for i, combo_part in enumerate(combo_parts):
                    pattern_part = pattern_parts[i]
                    if not pattern_part.startswith('$') and pattern_part != combo_part:
                        matches_so_far = False
                        break
                if matches_so_far:
                    return True

        return False

    def _execute_potential_combo(self):
        self.combo_job = _after(self.combo_window, self._delayed_potential_combo, fires_bindings=False)

    def execute(
        self,
        input_name: str,
        power: float = None,
        f0: float = None,
        f1: float = None,
        f2: float = None,
        x: float = None,
        y: float = None,
        value: float = None,
        at: float = None
    ):
        """An input, as an "input" job through `input_map_run`: its lookup
        under the lock, then the bindings it fired. Timed when it arrives,
        here or `at`, however late its job runs."""
        at = time.monotonic() if at is None else at
        run_job(lambda: locked(lambda: self.closed or self.lookup(input_name, power, f0, f1, f2,
                                                                  x, y, value), at), "input")

    def lookup(
        self,
        input_name: str,
        power: float = None,
        f0: float = None,
        f1: float = None,
        f2: float = None,
        x: float = None,
        y: float = None,
        value: float = None
    ):
        """An input's state changes, under the lock (`locked`). The bindings
        it fires run once the lock is let go. Its time (`now`) is when it
        arrived."""
        # Compute dur if this input map uses dur conditions
        if self.has_dur:
            dur = None
            if input_name.endswith("_stop"):
                base = input_name[:-5]
                start_time = self._start_timestamps.pop(base, None)
                if start_time is not None:
                    dur = (now() - start_time) * 1000
            elif input_name.endswith("_up"):
                base = input_name[:-3]
                start_time = self._start_timestamps.pop(base, None)
                if start_time is not None:
                    dur = (now() - start_time) * 1000
            self._context.update(power=power, f0=f0, f1=f1, f2=f2, x=x, y=y, value=value, dur=dur)
        else:
            # Store input context for actions and condition evaluation
            self._context.update(power=power, f0=f0, f1=f1, f2=f2, x=x, y=y, value=value)

        if self.has_mode_age:
            # A mode a binding switched to after this input arrived is new to it
            self._context[MODE_AGE] = max(0.0, (now() - self._mode_entered_at) * 1000)

        # A stop follows the start that fired. After an init start, only an
        # init stop fires, whenever the release comes; after a plain one,
        # only a plain stop.
        if self._init_starts:
            if input_name in self._init_starts:
                self._started_in_init[input_name] = self._context[MODE_AGE] < self._init_starts[input_name]
            else:
                base = self._release_of.get(input_name)
                if base in self._init_starts:
                    in_init = self._started_in_init.pop(base, False)
                    if in_init and base not in self._init_stops:
                        return
                    self._context[MODE_AGE] = 0.0 if in_init else float("inf")

        if self.hold_stages:
            if input_name in self.hold_stages:
                if self._hold_start(input_name):
                    return
                # A plain key next to the stages fires on press, as a start that fired
                if not (input_name in self.immediate_commands or input_name in self.delayed_commands
                        or input_name in self.immediate_conditional or input_name in self.delayed_conditional):
                    return
                self._holds[input_name]["fired"] = True
            base = self._release_of.get(input_name)
            # A debounced stop ends the hold through _hold_gate, once its wait is over
            if base in self.hold_stages and base not in self._hold_stop_debounced:
                if not self._end_hold(base):
                    return

        if input_name not in self.base_inputs:
            # Record start timestamp even if input not in base_inputs
            # (the start event itself may not be mapped, only the _up/_stop)
            if self.has_dur and input_name in self.base_pairs:
                self._start_timestamps[input_name] = now()
            return

        if self.has_chords:
            if input_name in self.base_pairs:
                self._held_inputs[input_name] = True
            elif input_name.endswith("_stop"):
                base = input_name[:-5]
                if base in self.base_pairs:
                    self._held_inputs[base] = False
            elif input_name.endswith("_up"):
                base = input_name[:-3]
                if base in self.base_pairs:
                    self._held_inputs[base] = False

        if input_name in self.base_pairs:
            stop_busy = self._debounce_busy.get(f"{input_name}_stop")
            up_busy = self._debounce_busy.get(f"{input_name}_up")
            if stop_busy:
                _cancel(stop_busy)
                self._debounce_busy[f"{input_name}_stop"] = False
                return
            if up_busy:
                _cancel(up_busy)
                self._debounce_busy[f"{input_name}_up"] = False
                return

        # The last input of a combo that just fired, again: the same noise
        # ending, not a new one. Dropped before it can touch a waiting combo.
        if input_name == self._combo_tail:
            return

        if self.combo_job:
            _cancel(self.combo_job)
            self.combo_job = None

        self.combo_chain = self.combo_chain + f" {input_name}" if self.combo_chain else input_name
        chain = self.combo_chain

        if self._try_chord_dispatch(chain):
            self.combo_chain = ""
            self.pending_combo = None
            self._hold_back_combo_tail(chain, input_name)
            return

        if chain in self.delayed_commands or (self.has_conditions and chain in self.delayed_conditional):
            if chain in self.immediate_commands:
                # possible if we have a ":now" defined
                self._execute_immediate_command(input_name, clear_chain=False)
            self._prepare_delayed_command()
            # From this input, not from when the combo fires: a repeat inside the window is the same noise
            self._hold_back_combo_tail(chain, input_name)
        elif self.has_conditions and chain in self.immediate_conditional:
            matched = self._dispatch_conditional(chain, self.immediate_conditional)
            if not matched and chain in self.immediate_commands:
                self._execute_immediate_command(input_name)
            else:
                self.combo_chain = ""
                self.pending_combo = None
                if matched:
                    self._hold_back_combo_tail(chain, input_name)
        elif chain in self.immediate_commands:
            if self._could_be_variable_pattern_start(chain):
                self._execute_potential_combo()
            else:
                self._execute_immediate_command(input_name)
        elif self.has_variables and self._try_variable_patterns(chain, self.immediate_variable_patterns):
            self._execute_immediate_variable_pattern()
            self._hold_back_combo_tail(chain, input_name)
        elif self.has_variables and self._try_variable_patterns(chain, self.delayed_variable_patterns):
            self._execute_delayed_variable_command()
            self._hold_back_combo_tail(chain, input_name)
        # Fallback to single input_name commands
        elif self.has_conditions and input_name in self.immediate_conditional:
            if self.pending_combo:
                self._delayed_combo_execute()
                fire(lambda: actions.sleep("20ms"))
            matched = self._dispatch_conditional(input_name, self.immediate_conditional)
            if not matched and input_name in self.immediate_commands:
                self._execute_single_immediate_command(input_name)
            else:
                self.combo_chain = ""
                self.pending_combo = None
        elif input_name in self.immediate_commands:
            self._execute_single_immediate_command(input_name)
        else:
            self._execute_potential_combo()

        # Record start timestamp for dur computation (gated)
        if self.has_dur and input_name in self.base_pairs:
            self._start_timestamps[input_name] = now()

# todo: try using the user's direct reference instead
input_map_saved = InputMap()

def input_map_reset():
    with state_lock:
        input_map_saved.input_map_user_ref = None
        input_map_saved._mode_cache = {}

def input_map_throttle(time_ms: int, single_input: str, command: callable, throttle_busy: dict):
    """Throttle the command once every time_ms. Under the lock."""
    if throttle_busy.get(single_input):
        return

    def unthrottle():
        throttle_busy[single_input] = False
    # Scheduled first: a release that can't be scheduled never leaves it busy
    _after(time_ms, unthrottle, fires_bindings=False)
    throttle_busy[single_input] = True
    command()

def input_map_debounce(time_ms: int, id: str, command: callable, debounce_busy: dict):
    """Debounce. For start/stop pairs, if the counterpart has a pending debounce
    when this one fires, cancel both (the pair was too brief to count). Under
    the lock."""
    if debounce_busy.get(id):
        _cancel(debounce_busy[id])

    def _fire():
        if id.endswith("_stop"):
            counterpart = id[:-5]
        elif id.endswith("_up"):
            counterpart = id[:-3]
        else:
            counterpart = None
        # Check counterparts: for start events, check both _stop and _up
        counterparts = [counterpart] if counterpart else [f"{id}_stop", f"{id}_up"]
        for cp in counterparts:
            pending = debounce_busy.get(cp)
            if pending:
                _cancel(pending)
                debounce_busy[cp] = False
                debounce_busy[id] = False
                return
        command()
        debounce_busy[id] = False

    debounce_busy[id] = _after(f"{time_ms}ms", _fire)

# Swapped by tests
_context_map = lambda: actions.user.input_map()

def input_map_run(job, source: str):
    """`input_map_run`'s default: the job here, on the thread that handed it over"""
    job()

def input_map_run_event(call):
    """`input_map_run_event`'s default: on cron, so a binding never waits on
    a listener"""
    cron.after("0ms", call)

def _phrases_set(change):
    input_map = _context_map()

    def run():
        if input_map_saved.input_map_user_ref != input_map:
            input_map_saved.setup(input_map)
            _mode_changed(input_map_saved.current_mode or "")
        phrases = dict(input_map_saved.phrases)
        change(phrases)
        if phrases == input_map_saved.phrases:
            return
        input_map_saved.set_phrases(phrases)
        event = InputMapEvent(type="phrase_change", mode=input_map_saved.current_mode or "")
        fire(lambda: run_event(lambda: input_map_event_trigger(event)))
    locked(run)

def input_map_phrase_set(input_name: str, phrase: str):
    _phrases_set(lambda phrases: phrases.update({input_name: phrase}))

def input_map_phrase_clear(input_name: str = ""):
    _phrases_set(lambda phrases: phrases.pop(input_name, None) if input_name else phrases.clear())

def input_map_phrases() -> dict:
    with state_lock:
        return dict(input_map_saved.phrases)

def input_map_run_coroutine(coroutine):
    print(f"input_map: async def {coroutine.__qualname__} didn't run: no package here runs async bindings")
    coroutine.close()

def input_map_handle(
    input_name: str,
    power: float = None,
    f0: float = None,
    f1: float = None,
    f2: float = None,
    x: float = None,
    y: float = None,
    value: float = None
):
    def lookup(input_map):
        if input_map_saved.input_map_user_ref != input_map:
            print("init input map")
            input_map_saved.setup(input_map)
            _mode_changed(input_map_saved.current_mode or "")
        input_map_saved.lookup(input_name, power=power, f0=f0, f1=f1, f2=f2, x=x, y=y, value=value)

    at = time.monotonic()
    input_map = _context_map()
    run_job(lambda: locked(lambda: lookup(input_map), at), "input")

def input_map_event_register(on_input: callable):
    with state_lock:
        event_subscribers.append(on_input)

def input_map_event_unregister(on_input: callable):
    with state_lock:
        try:
            event_subscribers.remove(on_input)
        except ValueError:
            # A hot reload made a new function
            for subscriber in event_subscribers:
                if same_callback(subscriber, on_input):
                    event_subscribers.remove(subscriber)
                    break

def input_map_event_trigger(event: InputMapEvent):
    with state_lock:
        subscribers = list(event_subscribers)
    notify(subscribers, event)

def _mode_changed(mode: str):
    """Listeners hear it once the lock is let go"""
    event = InputMapEvent(type="mode_change", mode=mode)
    fire(lambda: run_event(lambda: input_map_event_trigger(event)))

def input_map_mode_get() -> str:
    with state_lock:
        return input_map_saved.current_mode

def _mode_set(config: dict, mode: str):
    if mode not in config:
        raise ValueError(f"Mode '{mode}' not found in input_map")
    input_map_saved.setup_mode(mode)
    _mode_changed(mode)

def input_map_mode_set(mode: str):
    config = actions.user.input_map()
    locked(lambda: _mode_set(config, mode))

def input_map_mode_cycle() -> str:
    config = actions.user.input_map()

    def cycle():
        modes = list(config.keys())
        current_mode = input_map_saved.current_mode
        if current_mode not in modes:
            raise ValueError(f"Mode '{current_mode}' not found in input_map")
        next_mode = modes[(modes.index(current_mode) + 1) % len(modes)]
        _mode_set(config, next_mode)
        return next_mode
    return locked(cycle)

def input_map_mode_revert() -> str:
    def revert():
        if input_map_saved.previous_mode is not None:
            input_map_saved.setup_mode(input_map_saved.previous_mode)
            _mode_changed(input_map_saved.current_mode)
        return input_map_saved.current_mode
    return locked(revert)

def input_map_get(mode: str = None) -> dict:
    """Get the input map dict for the current or specified mode."""
    input_map = actions.user.input_map()
    if mode:
        if mode in input_map:
            return input_map[mode]
        raise ValueError(f"Mode '{mode}' not found in input_map")
    return input_map
