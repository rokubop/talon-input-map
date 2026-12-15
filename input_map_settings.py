"""
User-configurable settings for talon-input-map.
"""
from talon import Module

mod = Module()

mod.setting(
    "input_map_combo_window",
    type=int,
    default=300,
    desc="The time window (ms) to wait for a combo to complete",
)
mod.setting(
    "input_map_combo_tail_throttle_ms",
    type=int,
    default=90,
    desc="After a combo fires, its last input is ignored for this long (ms), or for that input's own throttle if longer. 0 leaves only the throttle.",
)
mod.setting(
    "input_map_init_window",
    type=int,
    default=300,
    desc="The window (ms) a bare ':init' binding covers after a mode is entered",
)
mod.setting(
    "input_map_edge_debounce_ms",
    type=int,
    default=0,
    desc="Debounce ms for edge-triggered region transitions. 0 = off.",
)
