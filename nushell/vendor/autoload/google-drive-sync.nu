module google_drive_sync {
    use ../lib/log.nu [
        log-step
        log-info
        log-ok
        log-warn
        log-header
        log-done
    ]

    # Private configuration
    const REMOTE_NAME = "gdrive-papers"
    const REMOTE = "gdrive-papers:"
    const FOLDER_ID = "1HXQvdsFStWTB9C5PyaKEyaZpmNe6JUXj"
    const DIR_NAME = "Drive/Papers linear types for js research"

    # ----------------------------------------------------------------
    # Private helpers
    # ----------------------------------------------------------------

    def local-dir [] {
        $env.HOME | path join $DIR_NAME
    }

    def ensure-rclone [] {
        if (which rclone | is-empty) {
            error make {
                msg: "rclone is not installed. Add pkgs.rclone to NixOS."
            }
        }
    }

    # Pass arguments as a list. This avoids shell-specific
    # line-continuation syntax and preserves paths containing spaces.
    def rclone-run [args: list<string>] {
        ^rclone ...$args

        let exit_code = $env.LAST_EXIT_CODE

        if $exit_code != 0 {
            error make {
                msg: $"rclone exited with code ($exit_code): rclone ($args | str join ' ')"
            }
        }
    }

    def rclone-capture [args: list<string>] {
        let res = (^rclone ...$args | complete)

        if $res.exit_code != 0 {
            error make {
                msg: $"rclone exited with code ($res.exit_code): rclone ($args | str join ' ')\n($res.stderr)"
            }
        }

        $res.stdout
    }
    def ensure-remote [] {
        ensure-rclone

        let remotes = (rclone-capture ["listremotes"] | lines)

        if not ($remotes | any {|remote| $remote == $REMOTE}) {
            error make {
                msg: "Missing remote 'gdrive-papers'. Run google-drive-sync-configure."
            }
        }
    }

    # ----------------------------------------------------------------
    # Public commands
    # ----------------------------------------------------------------

    # Configure Google Drive automatically.
    #
    # New remote:
    #   - Ask for OAuth Client ID and Secret.
    #   - Create remote with the target folder ID.
    #   - Open browser OAuth automatically.
    #
    # Existing remote:
    #   - Preserve existing credentials.
    #   - Update target folder ID.
    #   - Explicitly reconnect through browser OAuth.

    export def google-drive-sync-configure [] {
        ensure-rclone

        log-header "Google Drive configuration"

        let remotes = (rclone-capture ["listremotes"] | lines)

        let remote_exists = (
            $remotes | any {|remote| $remote == $REMOTE}
        )

        if $remote_exists {
            log-warn "Remote already exists. Reusing saved OAuth credentials."

            log-step "Updating Google Drive root folder..."

            rclone-run [
                "config"
                "update"
                $REMOTE_NAME
                $"root_folder_id=($FOLDER_ID)"
                "config_refresh_token=false"
            ]

        } else {
            log-step "Creating Google Drive remote with OAuth..."

            rclone-run [
                "config"
                "create"
                $REMOTE_NAME
                "drive"
                "scope=drive"
                $"root_folder_id=($FOLDER_ID)"
                "config_is_local=true"
            ]
        }

        log-step "Checking Google Drive authentication..."

        rclone-run [
            "config"
            "userinfo"
            $REMOTE
        ]

        log-step "Checking access to target folder..."

        rclone-run [
            "lsf"
            $REMOTE
            "--max-depth"
            "1"
        ]

        log-done "Google Drive configured successfully!"
    }

    # Initial synchronization.
    #
    # Path1 = local directory
    # Path2 = Google Drive
    #
    # Path2 wins when both sides have different versions of
    # a file with the same relative path.
    # Files existing on only one side are copied to the other.
    #
    # Always inspect the dry run before the real run.
    export def google-drive-sync-init [
        --dry-run (-n)
    ] {
        ensure-remote

        let local_dir = (local-dir)

        if not ($local_dir | path exists) {
            log-step $"Creating ($local_dir)"
            mkdir $local_dir
        }

        log-header "Initial Google Drive synchronization"

        if $dry_run {
            log-warn "DRY RUN: no files will be changed."

            rclone-run [
                "bisync"
                "--resync"
                "--resync-mode"
                "path2"
                "--dry-run"
                "--verbose"
                "--create-empty-src-dirs"
                $local_dir
                $REMOTE
            ]
        } else {
            rclone-run [
                "bisync"
                "--resync"
                "--resync-mode"
                "path2"
                "--verbose"
                "--create-empty-src-dirs"
                $local_dir
                $REMOTE
            ]
        }

        log-done "Initial synchronization completed!"
    }

    # Normal bidirectional synchronization.
    #
    # Changes on either side are propagated to the other.
    # Deletions are propagated too.
    export def google-drive-sync [
        --dry-run (-n)
    ] {
        ensure-remote

        let local_dir = (local-dir)

        if not ($local_dir | path exists) {
            error make {
                msg: "Local directory does not exist. Run google-drive-sync-init first."
            }
        }

        log-header "Google Drive bidirectional synchronization"

        if $dry_run {
            log-warn "DRY RUN: no files will be changed."

            rclone-run [
                "bisync"
                "--dry-run"
                "--verbose"
                "--create-empty-src-dirs"
                $local_dir
                $REMOTE
            ]
        } else {
            rclone-run [
                "bisync"
                "--verbose"
                "--create-empty-src-dirs"
                $local_dir
                $REMOTE
            ]
        }

        log-done "Synchronization completed!"
    }

    # Download from Google Drive.
    # Does not delete local files absent from Google Drive.
    export def google-drive-sync-pull [
        --dry-run (-n)
    ] {
        ensure-remote

        let local_dir = (local-dir)

        if not ($local_dir | path exists) {
            mkdir $local_dir
        }

        log-header "Downloading from Google Drive"

        let args = if $dry_run {
            [
                "copy"
                "--dry-run"
                "--progress"
                $REMOTE
                $local_dir
            ]
        } else {
            [
                "copy"
                "--progress"
                $REMOTE
                $local_dir
            ]
        }

        rclone-run $args

        log-done "Download completed!"
    }

    # Upload to Google Drive.
    # Does not delete remote files absent locally.
    export def google-drive-sync-push [
        --dry-run (-n)
    ] {
        ensure-remote

        let local_dir = (local-dir)

        if not ($local_dir | path exists) {
            error make {
                msg: $"Local directory does not exist: ($local_dir)"
            }
        }

        log-header "Uploading to Google Drive"

        let args = if $dry_run {
            [
                "copy"
                "--dry-run"
                "--progress"
                $local_dir
                $REMOTE
            ]
        } else {
            [
                "copy"
                "--progress"
                $local_dir
                $REMOTE
            ]
        }

        rclone-run $args

        log-done "Upload completed!"
    }

    # Compare local and remote files without modifying them.
    export def google-drive-sync-check [] {
        ensure-remote

        let local_dir = (local-dir)

        if not ($local_dir | path exists) {
            error make { msg: "Local directory does not exist." }
        }

        log-header "Comparing local directory and Google Drive"

        rclone-run [
            "check"
            "--progress"
            $local_dir
            $REMOTE
        ]

        log-done "Comparison completed!"
    }

    # List remote files.
    export def google-drive-sync-ls [] {
        ensure-remote

        rclone-run [
            "lsf"
            $REMOTE
            "--max-depth"
            "2"
        ]
    }
}

# Import ONLY public-facing commands into the shell.
use google_drive_sync [
    google-drive-sync-configure
    google-drive-sync-init
    google-drive-sync
    google-drive-sync-pull
    google-drive-sync-push
    google-drive-sync-check
    google-drive-sync-ls
]
