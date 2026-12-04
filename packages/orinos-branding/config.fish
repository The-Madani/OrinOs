if status is-interactive
    set -g fish_greeting
    # Global defaults only. Never write universal variables or change a
    # user's persistent configuration while starting a shell.
    set -g fish_color_normal e6edf3
    set -g fish_color_command 62d7cd
    set -g fish_color_param e6edf3
    set -g fish_color_quote e4bb78
    set -g fish_color_comment 9fb0c0
    set -g fish_color_error f08088
    set -g fish_color_autosuggestion 718493
    set -g fish_color_operator c3a5dc
    set -g fish_color_search_match --background=00b4aa 06231f
    set -g fish_pager_color_prefix --bold 00b4aa
    set -g fish_pager_color_completion e6edf3
end
