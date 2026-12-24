# Create a directory (including parent directories) and cd into it
def --env mkdircd [
    dir: path             # Directory path to create and enter
    --verbose (-v)        # Print a message for each created directory
    --fail-if-exists      # Fail if the directory already exists
] {
    %mkdir --verbose=$verbose --fail-if-exists=$fail_if_exists $dir
    cd $dir
}
