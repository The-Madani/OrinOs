function fish_prompt --description 'OrinOs two-line prompt'
    set -l last_status $status
    set -l marker '>'
    if fish_is_root_user
        set marker '#'
    end
    set_color 00b4aa
    printf 'OrinOs '
    set_color e6edf3
    printf '%s' (prompt_pwd --full-length-dirs 2)
    set_color 9fb0c0
    fish_vcs_prompt
    if set -q SSH_CONNECTION
        printf '  %s@%s' $USER (prompt_hostname)
    end
    if test $last_status -ne 0
        set_color f08088
        printf '  [%s]' $last_status
    end
    printf '\n'
    set_color 00b4aa
    printf '%s ' $marker
    set_color normal
end
