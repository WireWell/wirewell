# Contributing

Thanks for looking. WireWell is early, and the most useful things right now are:

- **Trying it.** Install it, run `ww init`, and have your AI write a feature. Open an issue for anything that was confusing, any rule that fired when it shouldn't have, or one that didn't fire when it should.
- **Fluency reports.** If an AI model wrote WireWell that broke a rule `ww check` missed, that's the most valuable bug there is. Include the sheet and what it did.
- **Small, focused pull requests.** One fix or rule per pull request, with a test.

## Working on the code

```bash
cd checker
python -m pytest -q                              # every test
python -m wirewell check ../examples/readable/good    # must stay clean
python -m wirewell check ../examples/readable/bad     # must keep finding every problem
python -m wirewell test ../examples/readable/good     # the example's checks must pass
```

The checker and runtime use only Python's standard library. Please keep it that way.

## How messages are written

Every message a person sees, whether a finding, an error or a doc, is written for someone who has never coded:

- Say what happened and what to do about it, in plain words.
- No jargon where an everyday word works.
- Never guess on the user's behalf. If something is unclear, say so and ask.

## Licence

By contributing you agree that your contribution is licensed under the [Apache License 2.0](LICENSE). The WireWell name and logo aren't covered by that licence; see [TRADEMARKS.md](TRADEMARKS.md).
