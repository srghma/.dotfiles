# 1. Disable the startup banner
$env.config.show_banner = false

# 2. Table styling (rounded, basic, compact, light, reinforced)
$env.config.table.mode = "light"

# 3. Enable Vi mode (default is "emacs")
$env.config.edit_mode = "vi"

# 4. History settings
$env.config.history = {
    file_format: "plaintext" # or "sqlite" for rich metadata
    max_size: 100_000
    sync_on_enter: true
}

$env.config.cursor_shape = {
    emacs: line
    vi_insert: line
    vi_normal: block
}

$env.config.keybindings ++= [
    # alt + h j k l should work exactly like arrow keys in all modes (insert mode, normal mode, or completition-menu mode) (thus be contenxt dependent)
    {
        name: alt_h_left
        modifier: alt
        keycode: char_h
        mode: [vi_insert, vi_normal]
        event: {
            until: [
                { send: MenuLeft }
                { edit: MoveLeft }
            ]
        }
    }
    {
        name: alt_j_down
        modifier: alt
        keycode: char_j
        mode: [vi_insert, vi_normal]
        event: {
            until: [
                { send: MenuDown }
                { send: Down }
            ]
        }
    }
    {
        name: alt_k_up
        modifier: alt
        keycode: char_k
        mode: [vi_insert, vi_normal]
        event: {
            until: [
                { send: MenuUp }
                { send: Up }
            ]
        }
    }
    {
        name: alt_l_complete_or_right
        modifier: alt
        keycode: char_l
        mode: [vi_insert, vi_normal]
        event: {
            until: [
                { send: MenuRight }
                { send: HistoryHintComplete }
                { edit: MoveRight }
            ]
        }
    }
    {
        name: shift_a_complete_or_end_insert
        modifier: shift
        keycode: char_a
        mode: [vi_normal]
        event: [
            {
                until: [
                    { send: HistoryHintComplete }
                    { edit: MoveToLineEnd }
                ]
            }
            { send: ViChangeMode, mode: insert }
            { edit: MoveToLineEnd }
        ]
    }
    {
        name: ctrl_u_delete_to_line_start
        modifier: control
        keycode: char_u
        mode: [vi_insert]
        event: { edit: CutFromLineStart }
    }
    {
        name: vi_visual_yank_system
        modifier: none
        keycode: char_y
        mode: vi_visual
        event: [
            { edit: CopySelectionSystem } # requires `version | get features | str contains "system-clipboard"`
            { send: SwitchMode, mode: vi_normal }
        ]
    }
    {
        name: ctrl_w_erase_small_word
        modifier: control
        keycode: char_w
        mode: [vi_insert]
        event: {
            edit: Erase
            motion: word
            word_kind: word
            edge: start
            direction: backward
        }
    }
    {
        name: alt_w_erase_big_word
        modifier: alt
        keycode: char_w
        mode: [vi_insert]
        event: {
            edit: Erase
            motion: word
            word_kind: longword
            edge: start
            direction: backward
        }
    }
]

# Use Neovim to edit the current command line (CTRL+o)
# $env.config.buffer_editor = "nvim"

# esc v v doesnt work
# $env.config.keybindings ++= [{
#     name: edit_command_line
#     modifier: none
#     keycode: char_v
#     mode: vi_normal
#     event: { send: OpenEditor }
# }]
