# OrinOs interface and desktop

Refinement of the existing orbital logo and teal identity, not a new brand.
The installer is an **Operate** surface: safe choices, readable Persian/English
copy and visible progress come before decoration. KDE remains familiar KDE.

| Token | Value | Role |
| --- | --- | --- |
| canvas | `#11161c` | Installer, Kitty and dark window background |
| surface | `#1a2029` | Secondary panels and inactive controls |
| foreground | `#e6edf3` | Primary text |
| secondary | `#9fb0c0` | Instructions and less important information |
| accent | `#00b4aa` | Current step, selected controls, primary action |
| warning | `#e4bb78` | Destructive-action explanations |

Noto Sans is the desktop/installer family; Noto Sans Mono is used for terminal
content. System fallbacks must work without downloading fonts. Text uses the
native platform scale; headings are 24–26 px, ordinary UI text 14 px.

The installer has a quiet workflow rail and a single content area. Advanced
disk choices are disclosed on demand; erase and manual controls never mix.
No unneeded animation, glass effects, third-party widgets or font downloads.
Persian is right-to-left; device paths, sizes and shell content stay readable.

The desktop uses the installed open-source Breeze components, OrinOs colours,
existing wallpaper and logo, a standard bottom panel and a branded Fish prompt.
It is a custom configuration, not a newly invented shell/compositor. Defaults
apply once per account; subsequent personal changes are preserved.

## Delivery checks

- [ ] Installer visual hierarchy and English/Persian captures
- [ ] KDE global theme, panel defaults, lock/login appearance and Kitty
- [ ] Fish prompt, palette, wrapper and no startup downloads
- [ ] Package contents, isolated tests and existing regression suite
- [ ] Report what is packaged versus what has actually run in a session
