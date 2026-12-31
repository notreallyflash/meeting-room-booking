# Personalisation: appearance concept (design only)

**Status: a design proposal. Nothing here is implemented, and nothing in the application
was changed to write it.** It belongs to D18 / FS-13, which remain design and prototyping
only. Clay & Linen stays the product's appearance and its default. Written 2026-12-31 on
the branch `feat/atrium-meeting-workspace`.

## 1. What is proposed

An **Appearance** panel where an employee chooses three things, sees the result before
keeping it, and can always return to the default:

| Choice | Options | Default |
|---|---|---|
| Mode | Light, Dark, Match my device | Light |
| Theme | Five curated presets (section 3) | Clay & Linen |
| Accent | The accent of any preset, chosen separately | The theme's own |

What is deliberately not proposed: a free colour picker, custom fonts, density settings,
per-page themes, or anything an office administrator sets for other people. Every
combination on offer has been checked for contrast in advance (section 4); a free picker
cannot promise that.

## 2. Principles

1. **Meaning never moves.** Green means available or done, amber means "cannot act here",
   red means an error or a destructive action. No theme or accent may use those hues, and
   no theme changes them. Booked and own-booking colours on the calendar stay
   distinguishable in every theme without relying on hue alone (edge weight and label, as
   today).
2. **Only tokens change.** Components already use semantic names (`bg-canvas`,
   `text-ink`, `bg-accent`). A theme is a different set of values for the same names;
   no component learns about themes.
3. **Contrast is a property of the set, not of the user's taste.** A preset ships only if
   every pairing in section 4 passes.
4. **Preview is honest.** The preview is the real interface in miniature, not a swatch.
5. **The default is one press away**, and is what a new or signed-out visitor sees.

## 3. Presets

Each preset is a canvas (page background), a surface (panels) and an accent. The neutrals
stay warm or cool to match the accent; text colours are shared within a mode.

| Preset | Character | Light accent | Dark accent |
|---|---|---|---|
| **Clay & Linen** (default) | Terracotta on warm linen | `#9c4f38` | `#e39a82` |
| Olive & Parchment | Muted green on cream | `#5f6b2d` | `#b9c47a` |
| Slate & Paper | Blue-grey on cool white | `#3f5873` | `#9db7d6` |
| Plum & Stone | Deep plum on warm grey | `#7b3f6c` | `#d7a0c8` |
| Teal & Sand | Sea green on sand | `#2c6e6f` | `#84c5c3` |

An ochre accent was considered and left out: it sits too close to the amber that means
"cannot act here" (principle 1).

Proposed dark neutrals (shared by all presets, tinted slightly per preset at build time):
canvas `#1d1815`, surface `#28211d`, text `#f3ebe3`, secondary text `#b9aca2`, control
border `#8a7b71`. Dark semantic colours: success `#8fcfa9`, warning `#e6b566`, danger
`#f0958c`.

## 4. Contrast

Computed with the WCAG 2.x formula from the values above. The light-mode figures for Clay
& Linen match those already recorded in `frontend/src/index.css`.

**Light mode** (canvas `#f6f1ea`, surface `#ffffff`)

| Accent | White text on accent (buttons) | Accent on canvas (links, focus ring) | Accent on surface |
|---|---|---|---|
| Clay `#9c4f38` | 5.9:1 | 5.2:1 | 5.9:1 |
| Olive `#5f6b2d` | 5.8:1 | 5.2:1 | 5.8:1 |
| Slate `#3f5873` | 7.4:1 | 6.5:1 | 7.4:1 |
| Plum `#7b3f6c` | 7.6:1 | 6.7:1 | 7.6:1 |
| Teal `#2c6e6f` | 5.9:1 | 5.2:1 | 5.9:1 |

**Dark mode** (canvas `#1d1815`, surface `#28211d`)

| Pairing | Ratio |
|---|---|
| Text on surface / on canvas | 13.4:1 / 14.9:1 |
| Secondary text on surface / on canvas | 7.2:1 / 7.9:1 |
| Control border on surface | 3.9:1 |
| Success / warning / danger on surface | 8.8:1 / 8.4:1 / 7.1:1 |

| Dark accent | Dark text on accent (buttons) | Accent on surface | Accent on canvas |
|---|---|---|---|
| Clay `#e39a82` | 7.7:1 | 6.9:1 | 7.7:1 |
| Olive `#b9c47a` | 9.4:1 | 8.5:1 | 9.4:1 |
| Slate `#9db7d6` | 8.5:1 | 7.7:1 | 8.5:1 |
| Plum `#d7a0c8` | 8.2:1 | 7.4:1 | 8.2:1 |
| Teal `#84c5c3` | 9.0:1 | 8.1:1 | 9.0:1 |

Every text pairing is above 4.5:1 and every control border and focus ring above 3:1. In
dark mode buttons carry dark text on a light accent, because white on these accents would
fail.

**Not yet computed, and required before any build:** the derived tints of each preset
(hover, pressed, soft accent, the calendar's booked, own and past states and their
edges). Each must be generated and checked the same way; the calendar has the tightest
pairings in the product (3.4:1 to 3.8:1 for edges today).

## 5. The Appearance panel

Reached from a new control beside the signed-in name at the top right (on a phone, beside
the avatar). There is no account menu today; adding one is part of this proposal.

```
Appearance                                              [ Reset to default ]

Mode      ( ) Light   ( ) Dark   (•) Match my device

Theme     [ Clay & Linen ✓ ]  [ Olive & Parchment ]  [ Slate & Paper ]
          [ Plum & Stone ]    [ Teal & Sand ]

Accent    (●) Theme's own   ( ) Clay  ( ) Olive  ( ) Slate  ( ) Plum  ( ) Teal

Preview   ┌────────────────────────────────────────────┐
          │ Room Schedule            [ Book a room ]   │
          │ 10:00  ▓ Your booking    ░ Someone else's  │
          │ ✓ Confirmed   ! Could not sync   Link      │
          └────────────────────────────────────────────┘

                                         [ Cancel ]  [ Use this appearance ]
```

- **Controls.** Mode and accent are radio groups; themes are a radio group of labelled
  cards. Each option is named in words; the swatch is decoration. The selected option is
  marked with a tick as well as a border.
- **Preview.** Choosing an option changes the preview at once and, after a short moment,
  the whole page behind the panel, so the real schedule can be seen in the new colours.
  Nothing is kept until "Use this appearance". Cancel, Escape, or leaving the panel
  restores what was in use. The preview shows the pairings that matter: a primary button,
  body and secondary text, a link, both booking colours, and the three status colours.
- **Reset.** "Reset to default" selects Light, Clay & Linen and the theme's own accent in
  the panel; it still needs "Use this appearance" to take effect, so it cannot be pressed
  by accident.
- **Match my device** follows the operating system's light or dark setting and changes
  with it while the page is open.
- **Motion.** The change of colours is instant for people who ask their device for
  reduced motion, and a short fade otherwise.
- **Forced colours** (Windows high contrast): the system's colours win; the panel says so
  and disables the theme and accent choices.

## 6. Decisions this needs before anyone builds it

| # | Question | Why it is not decided here |
|---|---|---|
| 1 | **Where is the choice remembered?** On the employee's account (follows them to every device, needs a column and an API field), or not at all in a first version (session only)? | The product guarantees that nothing about a signed-in person is kept in browser storage. A device-level preference in `localStorage` would be the usual technique and would need the owner to decide whether an appearance choice counts as "about a person". This proposal does not assume it. |
| 2 | Does the sign-in page follow the device's light or dark setting, since nobody is signed in yet? | Affects the first impression and the brand panel. |
| 3 | Are the emails and the calendar event text themed? | Proposed: no. They stay Clay & Linen. |
| 4 | Is dark mode in the first version, or presets first? | Dark mode touches every surface and the calendar's state colours; presets alone are a much smaller change. |

## 7. What a build would involve (for sizing only)

- Token sets: one block of custom properties per preset and mode, generated and
  contrast-checked by a script that fails the build on any pairing below its threshold.
- An attribute on the root element selecting the set; no component changes if every
  component already uses tokens (an audit is needed: a few raw colours may exist).
- The panel, its preview, and tests for keyboard use, restore-on-cancel and reset.
- Visual review of every screen in every preset and mode, by a person: the calendar, the
  dialogs, the administrator pages and the meeting workspace.
- Whatever decision 1 requires.

None of this is scheduled. D18 and FS-13 stay design-only until the owner says otherwise.
