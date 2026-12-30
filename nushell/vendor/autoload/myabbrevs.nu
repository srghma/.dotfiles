# Custom Git aliases
alias gaa = git add --all
alias gs = git status
alias n = nvim
alias r = yazi

export-env {
    let my_abbreviations = {
        gs: "git status"
        ghcr: "gh repo create ($env.PWD | path basename) --source=. --public --remote=origin --push"
        gpo: "git push -u origin (git rev-parse --abbrev-ref HEAD)"
        gpof: "git push -u origin (git rev-parse --abbrev-ref HEAD) --force-with-lease"
        glo: "git log"
        ggr: "git graph"
        grH: "git reset HEAD"
        gst: "git stash save"
        gsta: "git stash apply"
        "grH~": "git reset HEAD~"
        "grH~~": "git reset HEAD~~"
        "grH~~~": "git reset HEAD~~~"

        # From zshrc
        l: "lez --long --all"
        lt: "lez --tree --total-size --git-ignore --all"
        ltall: "lez --tree --total-size --all"
        nii: "nix profile add"
        node: "bun"
        antigravity: "antigravity-ide"

        # From zsh/system.sh
        n: "nvim"
        vim: "nvim"
        vimdiff: "nvim -d"
        # r: "ranger"
        r: "yazi"
        # z: "zsh"
        top: "htop"
        wifi: "nmtui"
        sctl: "systemctl"
        "share-wifi": "sudo create_ap wlp3s0 enp2s0 SrghmaWifi changemepassword"
        pjd: "cd ~/.dotfiles"
        pjdot: "cd ~/.dotfiles"
        pjodot: "cd ~/.dotfiles; nvim"
        # nh: "n-history"
        rmf: "rm -rfd"
        rkt: "rtk"
        c: "copyq add -"
        # nix: "nix --extra-access-tokens $\"github.com=(gh auth token | str trim)\""

        # Docker - ReMove - All - Containers - (and) - Images
        # drmaci: "try { docker stop ...(docker ps -aq | lines) }; try { docker rm ...(docker ps -aq | lines) }"
    }

    # Safely get current abbreviations if already defined, or fallback to an empty record
    let current = ($env.config? | get -o abbreviations | default {})
    $env.config.abbreviations = ($current | merge $my_abbreviations)
}
