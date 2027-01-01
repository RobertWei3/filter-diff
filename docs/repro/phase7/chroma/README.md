# Dotted field compatibility question

Use CPython 3.14.8 on macOS arm64. Run in this directory. No account,
external model or filter-diff installation is needed. The script creates
a unique in-memory collection with one explicit embedding.

```sh
python3.14 -m venv env
env/bin/python -I -m pip install -r requirements.txt
env/bin/python -I -m pip check
env/bin/python -I repro.py
env/bin/python -I -c 'import runpy; runpy.run_path("repro.py")["test_dotted_path"]()'
```

The script exits 1 for the specific mismatch and 0 for the expected empty
result. A setup failure, unexpected response or failed positive control
returns 2. Discard timeouts. The last command independently asserts the
proposed contract and currently raises on the dotted path.

## Issue draft

**Should a dotted Chroma metadata filter match an unrelated top-level key?**

Using chroma-haystack 6.0.2, Haystack 3.6.0 and chromadb 1.5.9, I wrote
document a with just a scalar team field set to search. Unfiltered
read-back confirms that metadata. A filter on meta.team equal to search
correctly returns a. Changing only the field to meta.author.team also
returns a, although author is absent.

Under a path interpretation I would expect an empty result. If nested
paths are unsupported, would an explicit rejection be appropriate?
The example does not require writing a nested object. The behavior may
be intentional and I have no evidence of a version transition.

## Local review

GitHub issue and PR searches in deepset-ai/haystack-core-integrations for
`chroma nested metadata` and `chroma dotted` found no clear match among
the reviewed results. [Issue 4500](https://github.com/deepset-ai/haystack-core-integrations/issues/4500)
concerns single-condition groups. This limited search cannot establish
novelty. No submission is recommended pending contract review.
