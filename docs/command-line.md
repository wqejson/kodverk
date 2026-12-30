# Command line

You don't need this. The page does it all. It is for running one task by hand.

```sh
export PATH="/path/to/kodverk:$PATH"
cd your-project
kodverk init
```

## One task, start to finish

```sh
kodverk create "Check email on login" \
  --goal "Reject broken addresses" \
  --scope src/login.py tests/test_login.py \
  --verify "python3 -m unittest" \
  --agent claude

kodverk start KV-001     # makes a copy of the project for it
kodverk run KV-001       # opens Claude Code or Codex there

# commit the work in that copy, then
kodverk finish KV-001 --summary "Added the check" --tests "All passed" --remaining "None"

# merge its branch yourself, then
kodverk done KV-001
```

## Out of limit? Hand it over

Close the first agent, then:

```sh
kodverk transfer KV-001 codex
kodverk run KV-001
```

The other agent gets the same files and a note.

## Everything else

| Command | What it does |
| --- | --- |
| `kodverk list` | Shows all tasks |
| `kodverk show KV-001` | Shows one task with its history |
| `kodverk pause KV-001` | Puts it on hold |
| `kodverk cancel KV-001` | Drops it and keeps the files |
| `kodverk extend KV-001 path` | Lets it change more files |
| `kodverk plan "Goal"` | Prints a prompt that asks an AI for a list of tasks |
| `kodverk import tasks.json` | Adds that list |

`kodverk <command> --help` shows all options.
