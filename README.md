![Version](https://img.shields.io/badge/version-2.0.0-blue)
![Status](https://img.shields.io/badge/status-stable-green)
![License](https://img.shields.io/badge/license-MIT-green)

# Talon Input Map

![Preview](preview.svg)

This is an alternate way to define your noises, parrot, foot pedals, face gestures, or other input sources in a way that supports:
- combos
- mode switching
- throttling
- debounce
- variable inputs
- greater than or less than for `power`, `f0`, `f1`, `f2`, `x`, `y`, `value`, or `dur`
- tap vs hold, via `dur`
- fire only once a sound has lasted a while, via `dur`
- bindings scoped to the moment a mode is entered
- chords: one input while another is held

> Formerly known as `parrot_config`.

## Installation

Clone this repo into your [Talon](https://talonvoice.com/) user directory:

```sh
# mac and linux
cd ~/.talon/user

# windows
cd ~/AppData/Roaming/talon/user

git clone https://github.com/rokubop/talon-input-map/
```

## Features

```py
"pop":                ("click",   lambda: actions.mouse_click(0))        # basic
"pop cluck":          ("combo",   lambda: actions.mouse_click(2))        # combo
"pop:now":            ("start",   lambda: actions.user.start())          # combo prefix, fire now too
"hiss:th_90":         ("scroll",  lambda: actions.user.scroll_down())    # throttle 90ms
"hiss_stop:db_100":   ("stop",    lambda: None)                          # debounce 100ms
"tut $noise":         ("reverse", lambda noise: reverse(noise))          # variable
"pop:power>10":       ("loud",    lambda: actions.user.strong_click())   # condition
"pop:else":           ("soft",    lambda: actions.mouse_click(0))        # fallback
"left_up:dur<300":    ("tap",     lambda: actions.user.tap())            # held under 300ms
"left_up:dur>=300":   ("hold",    lambda: actions.user.hold())           # held 300ms or more
"hiss:dur>=200":      ("charge",  lambda: actions.user.charge())         # only once held 200ms
"pop:power>10:th_100":("burst",   lambda: actions.user.strong_click())   # compose
"hiss:init":          ("redirect",lambda: actions.user.other_mode())     # first 300ms of a mode
"pedal + pop":        ("R click", lambda: actions.mouse_click(1))        # chord: pop while pedal held
```

[Modes](#modes) | [Single](#single) | [Options](#options) | [Now](#now) | [Init window](#init-window) | [Duration](#condition-duration) | [Chord](#chord) | [Edge debounce](#edge-debounce) | [Settings](#settings) | [Legend](#legend) | [Events](#events) | [Channels](#channels---multiple-input-maps-at-the-same-time)

## Table of Contents
- [Talon Input Map](#talon-input-map)
  - [Installation](#installation)
  - [Features](#features)
  - [Table of Contents](#table-of-contents)
  - [Usage - simple](#usage---simple)
  - [Modes](#modes)
  - [Single](#single)
  - [Options](#options)
  - [Legend](#legend)
  - [Events](#events)
  - [Mode actions](#mode-actions)
  - [Other actions](#other-actions)
  - [Channels - multiple input maps at the same time](#channels---multiple-input-maps-at-the-same-time)
  - [Single actions](#single-actions)
  - [Checking keys](#checking-keys)
  - [Override how things run](#override-how-things-run)
  - [Testing](#testing)
  - [Dependencies](#dependencies)
  - [More Talon packages](#more-talon-packages)

## Usage - simple

1. Call `user.input_map_handle` from a talon file.
    ```talon
    parrot(pop): user.input_map_handle("pop")
    ```

2. Define your input map in a python file and return it in a context action.
    ```py
    input_map = {
        "pop": ("click", lambda: actions.mouse_click(0)),
        "tut": ("cancel", lambda: actions.key("escape")),
        "tut tut": ("close window", lambda: actions.key("alt+f4")),
    }
    ```

3. Pass that input map to the context action:
    ```py
    @ctx.action_class("user")
    class Actions:
        def input_map():
            return input_map
    ```

## Modes

Instead of a flat input map, use a dict of modes where keys are mode names:

```py
input_map = {
    "default": {
        "pop": ("click", lambda: actions.mouse_click(0)),
        "tut": ("cancel", lambda: actions.key("escape")),
    },
    "combat": {
        "pop": ("attack", lambda: actions.mouse_click(1)),
        "tut": ("block", lambda: actions.user.game_key("q")),
    },
}
```

Switch modes:
```py
actions.user.input_map_mode_set("combat")
```

The `"default"` key is required - it's how input map detects that modes are being used, and it's the initial mode on startup. Use `{**base, ...}` to inherit from a base mode and override specific inputs. See [all mode actions](#mode-actions).

## Single

![Single](preview_single.svg)

If you don't need a full input map and just want mode switching for one or two inputs:

```py
pop_map = {
    "click":  ("left click", lambda: actions.mouse_click(0)),
    "repeat": ("repeat",     lambda: actions.core.repeat_command(1)),
}

@mod.action_class
class Actions:
    def my_pop():
        """handle pop"""
        actions.user.input_map_single("pop", pop_map)
```
```talon
parrot(pop): user.my_pop()
```
```py
actions.user.input_map_single_mode_set("pop", "repeat")
```

Each name has independent state. See [all single actions](#single-actions).

## Options

**Basic**
```talon
parrot(pop): user.input_map_handle("pop")
```
```py
"pop": ("click", lambda: actions.mouse_click(0)),
```
A binding can be an `async def`. It runs if a package overrides `user.input_map_run_coroutine`, else prints.

Each input is a job through `user.input_map_run(job, source)`, `source` "input": input-map decides what the input fires, then runs those bindings. The default runs a job in place. A package can override it to run jobs on threads of its own. input-map changes its state under a lock of its own, never held while a binding runs, so a binding can switch modes and inputs from other threads go on meanwhile.

A binding runs once input-map has decided everything about its input. So a binding that switches modes changes what the next input does, not the input that ran it: that one's other bindings and its event are the mode it arrived in. Switching modes also forgets what the old mode was tracking, a hold's start say, so a stop that comes after the switch has no duration.

Listeners hear an input's event as it's recognized, before its bindings, through `user.input_map_run_event`: on Talon's cron by default, so a slow listener never holds up a binding.

An input is timed when it arrives, when `input_map_handle` is called, even if its job runs later: its duration and its mode's age.

Windows (a throttle, a combo, a debounce, a hold stage, an edge debounce) count from when the input that opened them is looked up, and end when their own timer runs, on Talon's cron or the scheduler a package gives (`input_map_scheduler`). Never sooner from a later input or another window's timer. A stall that holds up the inputs holds up the window as long, so the same spacing reads the same: a parrot echo of one sound stays inside its throttle. The bindings a window fires are a job with `source` "timer". A mode switch drops a combo's or an edge debounce's fire still waiting.

**Combo**
```talon
parrot(pop):   user.input_map_handle("pop")
parrot(cluck): user.input_map_handle("cluck")
```
```py
"pop":       ("click", lambda: actions.mouse_click(0)),
"pop cluck": ("combo", lambda: actions.mouse_click(2)),  # pop delayed 300ms waiting for cluck
```
Combo window is `user.input_map_combo_window` (300ms default).

After a combo fires, its last input is ignored for `user.input_map_combo_tail_throttle_ms` (90ms default), or for that input's own throttle if longer. A noise that wobbles as it ends then doesn't fire again on its own: `pop hiss` doesn't become `pop hiss` + `hiss`.

**Now**
```py
"pop:now":   ("jump start", lambda: actions.user.jump_start()),
"pop pop":   ("full jump",  lambda: actions.user.full_jump()),
```
When you add a combo like `pop pop` or `pop cluck`, the first noise (`pop`) becomes a 300ms deferred action (waiting for the next input to see if it forms a combo). Use `:now` to fire it immediately and still track the combo.

**Throttle / Debounce**
```talon
parrot(hiss):      user.input_map_handle("hiss")
parrot(hiss:stop): user.input_map_handle("hiss_stop")
```
```py
"hiss:th_90":       ("scroll", lambda: actions.user.scroll_down()),  # at most once per 90ms
"hiss_stop:db_100": ("stop",   lambda: None),                       # wait 100ms before stopping
```
Use `":th"` or `":db"` for defaults. Throttle goes on starts and covers every key of that sound. Debounce goes on stops: a start inside the wait cancels the stop, bridging gaps in a held noise.

To fire only once a sound has lasted a while, use `dur`: `"hiss:dur>=200"`. See [duration](#condition-duration).

**Init window**
```py
"hiss:init": ("canvas scale",  lambda: actions.user.canvas_scale()),
"hiss":      ("canvas resume", lambda: actions.user.canvas_resume()),
```
Use `hiss:init` to declare how hiss should behave if triggered within `300ms` of activating the input map mode.

Writing `hiss:init` is the same as writing `hiss:init_300` (user setting).

`hiss:init_1000` means within the first `1000ms` of activating the input map mode, `hiss` will behave according to the `init_1000` definition.

Cannot be combined with `":else"`.
Pair `":init"` with a plain unconditioned key, as above.

A stop follows the start that fired. After `hiss:init`, the release fires `hiss_stop:init`, even once the window has closed, and never plain `hiss_stop`.

**Variable pattern**
```talon
parrot(tut): user.input_map_handle("tut")
```
```py
"tut $noise": ("reverse", lambda noise: actions.user.reverse(noise)),  # captures next input
```

**Condition (power, f0, f1, f2)**
```talon
parrot(pop): user.input_map_handle_parrot("pop", power, f0, f1, f2)
```
```py
"pop:power>10": ("loud click", lambda: actions.user.strong_click()),
"pop:else":     ("soft click", lambda: actions.mouse_click(0)),
```
Requires `input_map_handle_parrot` to access `power`, `f0`, `f1`, `f2`. Operators: `>`, `<`, `>=`, `<=`, `==`, `!=`.

`else` fires on every pop the conditions don't catch. A plain `"pop"` does the same, so use one or the other.

**Condition (gaze)**
```talon
face(gaze_xy): user.input_map_handle_xy("gaze", gaze_x, gaze_y)
```
```py
"gaze:x<-0.5": ("look left",  lambda x, y: actions.user.aim_left(x, y)),
"gaze:x>0.5":  ("look right", lambda x, y: actions.user.aim_right(x, y)),
"gaze:else":   ("neutral",    lambda: None),
```
Requires `input_map_handle_xy` for `x`, `y`. Adding `else` makes it edge-triggered - fires once per region transition instead of every event.

**Condition (face value)**
```talon
face(dimple_left:change): user.input_map_handle_value("dimple_left", value)
```
```py
"dimple_left:value>0.5": ("ability on",  lambda: actions.user.activate()),
"dimple_left:else":      ("ability off", lambda: actions.user.deactivate()),
```
Requires `input_map_handle_value` for `value`.

**Condition (duration)**
```talon
parrot(hiss):      user.input_map_handle("hiss")
parrot(hiss:stop): user.input_map_handle("hiss_stop")
```
```py
"hiss_stop:dur<300":  ("brief",     lambda: actions.user.tap()),
"hiss_stop:dur>=300": ("sustained", lambda: actions.user.hold()),
```
On a `_stop` or `_up` key, `dur` is how long the input was held.

On a start, `dur` takes only `>=` or `>`, and fires while the input is held:
```py
"hiss":           ("move",   lambda: actions.user.move()),     # on press
"hiss:dur>=300":  ("charge", lambda: actions.user.charge()),   # still held at 300ms
"hiss:dur>=1000": ("burst",  lambda: actions.user.burst()),    # still held at 1000ms
"hiss_stop":      ("stop",   lambda: actions.user.stop()),
```
Released early, nothing from the stages fires. A stop only fires if a start did.

**Bool (noise start/stop)**
```py
noise.register("hiss", lambda active: actions.user.input_map_handle_bool("hiss", active))
```
```py
"hiss":      ("scroll", lambda: actions.user.scroll_down()),
"hiss_stop": ("stop",   lambda: None),
```
Maps `True` to `"hiss"`, `False` to `"hiss_stop"`.

**Chord**
```py
"pedal_left":           ("hold",    lambda: actions.user.hold_action()),
"pedal_left_stop":      ("release", lambda: actions.user.release_action()),
"pop":                  ("click",   lambda: actions.mouse_click(0)),
"pedal_left + pop":     ("R click", lambda: actions.mouse_click(1)),   # pop while pedal held
```
Experimental. The left side of `+` is the **held** input - must be stateful (has a `_stop` pair or if/else edge-triggered conditions). The right side is the **activator** - the discrete event. While the held input is active, the chord's action fires instead of the normal action. Otherwise the normal action fires.

Works with edge-triggered held inputs too:
```py
"gaze:x<-0.5":    ("look left",  lambda: ...),
"gaze:else":       ("neutral",    lambda: ...),
"gaze + pop":      ("gaze click", lambda: actions.mouse_click(1)),  # pop while gaze active (non-else)
```

Conditions on the held side target specific regions:
```py
"gaze:x<500 + pop":  ("left click",  lambda: actions.mouse_click(0)),  # pop while gaze x<500
"gaze:x>=500 + pop": ("right click", lambda: actions.mouse_click(1)),  # pop while gaze x>=500
```

**Edge debounce**

`user.input_map_edge_debounce_ms` setting is for helping with `>` and `<` edge-triggered conditions, to prevent rapid flicker when crossing the threshold.

**Context params**
```py
"pop:power>10":    ("loud", lambda power: actions.user.click(power)),
"gaze:x<-0.5":     ("aim",  lambda x, y: actions.user.aim(x, y)),
"hiss_stop":       ("held", lambda dur: print(dur)),
```

**Composing modifiers**

Conditions, throttle, and debounce can be combined:
```py
"pop:power>10:th_100": ("throttled loud click", lambda: actions.user.strong_click()),
```
Modifiers go on single inputs, not combos or variable keys. A combo uses the throttle of its sounds.

A key that can't work prints why and what to write instead, and is skipped. The rest of the map still loads.

**Settings**
```talon
settings():
    user.input_map_combo_window = 300     # ms to wait for a combo
    user.input_map_combo_tail_throttle_ms = 90  # ms a combo's last input is ignored after it, 0 = only its throttle
    user.input_map_init_window = 300      # window a bare ":init" covers
    user.input_map_edge_debounce_ms = 0   # edge transition debounce, 0 = off
```

---

## Legend

Get a `{input: label}` dict for the current mode - useful for building HUDs or debug displays:
```py
legend = actions.user.input_map_get_legend()
# {"pop": "click", "tut": "cancel"}
```

## Events

Listen to every input that fires through input map:
```py
def on_input(event):
    print(event.input, event.label, event.mode)

actions.user.input_map_event_register(on_input)
actions.user.input_map_event_unregister(on_input)

actions.user.input_map_channel_event_register("combat", on_input)
actions.user.input_map_channel_event_unregister("combat", on_input)
```

Works globally across input map, channels, and singles. The channel variants only see one channel.

## Say a phrase

Make an input say one of your voice commands instead of its own binding:
```talon
pop <phrase>: user.input_map_phrase_set("pop", "{phrase}")
```
```py
actions.user.input_map_phrase_clear("pop")  # back to its own binding, "" for all
actions.user.input_map_phrases()            # {"pop": "jump"}
```

Applies in every mode. Throttle and combos stay, the release does nothing. Listeners get a `phrase_change` event. Channels have the same: `input_map_channel_phrase_set(channel, input, phrase)`, `input_map_channel_phrase_clear(channel, input)` and `input_map_channel_phrases(channel)`.

If you say a phrase that isn't a command, the input keeps what it had and a notification says so. A package can override `user.input_map_phrase_refused(input, phrase, channel)` to show it another way. A phrase set by code isn't checked.

## Mode actions

```py
actions.user.input_map_mode_set("combat")
actions.user.input_map_mode_cycle()
actions.user.input_map_mode_revert()
actions.user.input_map_mode_get()
```

## Other actions

```py
actions.user.input_map_get()          # input map dict for the current mode
actions.user.input_map_get("combat")  # for a named mode
actions.user.input_map_reset()        # drop the cache, re-read on the next input
```

Read voice commands out of a `.talon` file, for HUDs that list both noises and commands:
```py
actions.user.input_map_get_talon_commands("talon-game-sheepy/sheepy_game.talon")
# {"jump": 'user.gamekit_gamepad_button_tap("a")', ...}

actions.user.input_map_get_talon_commands_grouped("talon-game-sheepy/sheepy_game.talon")
# {"WASD": ["go", "back"], "Combat": ["hit", "strong"]}   # grouped by "# Section" comments
```

## Channels - multiple input maps at the same time

Instead of the context approach, you can use channels to have multiple input maps active at the same time. Each channel is registered by name and processes inputs independently.

1. Register channels from a python file:
    ```py
    navigation_map = {
        "pop": ("select", lambda: actions.mouse_click(0)),
        "hiss:th_100": ("scroll", lambda: actions.user.scroll_down()),
    }
    combat_map = {
        "cluck": ("attack", lambda: actions.mouse_click(0)),
        "cluck cluck": ("heavy attack", lambda: actions.mouse_click(1)),
    }

    actions.user.input_map_channel_register("navigation", navigation_map)
    actions.user.input_map_channel_register("combat", combat_map)
    ```

2. Route inputs to channels from a talon file:
    ```talon
    parrot(pop):        user.input_map_channel_handle("navigation", "pop")
    parrot(hiss):       user.input_map_channel_handle("navigation", "hiss")
    parrot(cluck):      user.input_map_channel_handle("combat", "cluck")
    ```

3. Channels support modes, events, bool handlers, and all the same features:
    ```py
    actions.user.input_map_channel_mode_set("combat", "defensive")
    actions.user.input_map_channel_mode_cycle("combat")
    actions.user.input_map_channel_mode_revert("combat")
    actions.user.input_map_channel_mode_get("combat")
    actions.user.input_map_channel_get("combat")
    actions.user.input_map_channel_get_legend("combat")
    actions.user.input_map_channel_list()
    actions.user.input_map_channel_unregister("combat")
    ```

4. Various `_handle` methods are the similar to the non-channel ones.
    ```talon
    parrot(pop):              user.input_map_channel_handle_parrot("combat", "pop", power, f0, f1, f2)
    face(gaze_xy):            user.input_map_channel_handle_xy("combat", "gaze", gaze_x, gaze_y)
    face(dimple_left:change): user.input_map_channel_handle_value("combat", "dimple_left", value)
    ```
    ```py
    noise.register("hiss", lambda active: actions.user.input_map_channel_handle_bool("combat", "hiss", active))
    ```

5. Registering a channel again replaces its map, starting in the mode given when the new map has it. Unregistering cancels its pending combos, holds and debounces. An input on a channel that isn't registered is dropped, with one warning.
    ```py
    actions.user.input_map_channel_register("combat", combat_map, "defensive")
    ```

6. For code that handles many inputs, fetch a plain callable once. Each input then skips an action call:
    ```py
    handle = actions.user.input_map_channel_handler("combat")
    handle("pop")
    handle("pop", power, f0, f1, f2)
    handle("gaze", x=gaze_x, y=gaze_y)
    ```

## Single actions

```py
actions.user.input_map_single_mode_set("pop", "repeat")
actions.user.input_map_single_mode_cycle("pop")
actions.user.input_map_single_mode_revert("pop")
actions.user.input_map_single_mode_get("pop")
actions.user.input_map_single_get_legend("pop", pop_map)
```

```py
actions.user.input_map_single_parrot("pop", pop_map, power, f0, f1, f2)
actions.user.input_map_single_xy("gaze", gaze_map, x, y)
actions.user.input_map_single_value("dimple_left", dimple_map, value)
actions.user.input_map_single_bool("hiss", hiss_map, active)
```

Map formats - just callables, with labels, or expanded for combos/chords:
```py
# Just callables
pop_map = {
    "click":  lambda: actions.mouse_click(0),
    "repeat": lambda: actions.core.repeat_command(1),
}

# With labels
pop_map = {
    "click":  ("left click", lambda: actions.mouse_click(0)),
    "repeat": ("repeat",     lambda: actions.core.repeat_command(1)),
}

# Expanded - for combos/chords
pop_map = {
    "click": {
        "pop":     ("click",        lambda: actions.mouse_click(0)),
        "pop pop": ("double click", lambda: actions.mouse_click(0, 2)),
    },
}
```

## Checking keys

For editors, previews and HUDs. Nothing here loads a map or runs a binding:

| Action | |
|--------|---|
| `input_map_check(input_map)` | Every key that can't work, and why |
| `input_map_key_parse(key)` | A key's inputs, chord and modifiers |
| `input_map_key_options(key)` | What can still go on a key |
| `input_map_types()` | Modifiers, condition variables and operators, with descriptions |
| `input_map_event_simulate(input, label)` | Send listeners an event as if the input fired |

## Override how things run

Not for calling. A package overrides these to run things its own way:

| Action | Default |
|--------|---------|
| `input_map_run(job, source)` | Runs an input's or a timer's job in place |
| `input_map_run_event(call)` | Tells listeners, on Talon's cron |
| `input_map_run_phrase(phrase)` | Says the phrase with `mimic` |
| `input_map_run_coroutine(coroutine)` | Prints that nothing runs an `async def` |
| `input_map_scheduler()` | None: timers run on Talon's cron |

## Testing

To run the test suite, open the Talon REPL and run:

```python
actions.user.input_map_tests()
```

## Dependencies
none

## More Talon packages
Check out my other Talon packages for UI, mouse control, parrot, and more at [talon-hub-roku](https://github.com/rokubop/talon-hub-roku).
