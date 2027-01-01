# Regression control for empty membership

Use CPython 3.14.8 on macOS arm64. Run in this directory, outside the
checkout if desired. Only one synthetic point and an embedded client are
needed. No model, service or credentials are used.

```sh
python3.14 -m venv old
old/bin/python -I -m pip install -r requirements.txt
old/bin/python -I -m pip check
old/bin/python -I repro.py
old/bin/python -I -c 'import runpy; runpy.run_path("repro.py")["test_empty_membership"]()'
python3.14 -m venv fixed
fixed/bin/python -I -m pip install -r fixed.txt
fixed/bin/python -I -m pip check
fixed/bin/python -I repro.py
fixed/bin/python -I -c 'import runpy; runpy.run_path("repro.py")["test_empty_membership"]()'
```

Run each command independently. The old script exits 1 and the regression
test raises on empty membership. Both fixed commands exit 0. An unexpected
response or setup error exits 2 in the script. Discard timeouts.

## Issue draft for reference only

**Empty membership returns a document on Qdrant scan and retrieval**

With qdrant-haystack 14.0.1, Haystack 3.6.0 and qdrant-client 1.20.0,
write document a with tag x. Equality to x returns a through both APIs.
Membership in an empty set should match nothing. Both calls instead
return a. Changing only qdrant-haystack to 14.0.2 yields two empty
responses and retains both positive results.

This is covered by [issue 4334](https://github.com/deepset-ai/haystack-core-integrations/issues/4334)
and [fix 4346](https://github.com/deepset-ai/haystack-core-integrations/pull/4346).
Do not file a duplicate.
