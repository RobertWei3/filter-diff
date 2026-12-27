# Phase 1 case inventory

All 24 original core IDs are unchanged. All 20 kit tests use shared YAML now. No original scenario is excluded.
The CLI and pytest use the same metadata, stable IDs and explicit expectations. Vectors and content are synthetic.
The filterable dataset retains the original three groups of six metadata records. The date threshold is fixed so an upstream fixture timezone cannot change the expected IDs.
Empty-list and empty-group probes using 18 documents stay separate from the five-document core probes.

The core dataset uses documents a through e. The nested dataset includes a missing author and a missing team.
The odd dataset deliberately mixes an object, a string and an empty object. Filterable IDs use the original document category and group number.
An exploratory row compares the target with the live InMemory result. A list of IDs is an exact assertion, including an empty list.

| Source | Destination | Data and filter | Expected IDs |
|---|---|---|---|
| `eq-string` | `eq-string` | [core](../cases/core.yaml) | a |
| `ne-missing-field` | `ne-missing-field` | [core](../cases/core.yaml) | live reference |
| `eq-none` | `eq-none` | [core](../cases/core.yaml) | live reference |
| `eq-int-vs-float` | `eq-int-vs-float` | [core](../cases/core.yaml) | live reference |
| `eq-bool-vs-int` | `eq-bool-vs-int` | [core](../cases/core.yaml) | live reference |
| `eq-int-vs-bool` | `eq-int-vs-bool` | [core](../cases/core.yaml) | live reference |
| `in-list` | `in-list` | [core](../cases/core.yaml) | live reference |
| `not-in-missing-field` | `not-in-missing-field` | [core](../cases/core.yaml) | live reference |
| `in-empty-list` | `in-empty-list` | [core](../cases/core.yaml) | [] |
| `not-in-empty-list` | `not-in-empty-list` | [core](../cases/core.yaml) | live reference |
| `in-non-list` | `in-non-list` | [core](../cases/core.yaml) | live reference |
| `gt-number` | `gt-number` | [core](../cases/core.yaml) | live reference |
| `gte-number` | `gte-number` | [core](../cases/core.yaml) | live reference |
| `gt-none` | `gt-none` | [core](../cases/core.yaml) | live reference |
| `gt-plain-string` | `gt-plain-string` | [core](../cases/core.yaml) | live reference |
| `gt-date` | `gt-date` | [core](../cases/core.yaml) | live reference |
| `eq-date-timezone` | `eq-date-timezone` | [core](../cases/core.yaml) | live reference |
| `and-basic` | `and-basic` | [core](../cases/core.yaml) | live reference |
| `or-basic` | `or-basic` | [core](../cases/core.yaml) | live reference |
| `not-semantics` | `not-semantics` | [core](../cases/core.yaml) | live reference |
| `and-empty` | `and-empty` | [core](../cases/core.yaml) | live reference |
| `or-empty` | `or-empty` | [core](../cases/core.yaml) | live reference |
| `nested-logic` | `nested-logic` | [core](../cases/core.yaml) | live reference |
| `nested-key` | `nested-key` | [core](../cases/core.yaml) | e |
| `test_draft_nested_eq` | `nested-eq` | [nested](../cases/nested.yaml) | search_1_berlin, search_3 |
| `test_draft_nested_ne` | `nested-ne` | [nested](../cases/nested.yaml) | infra_1, no_author, no_team |
| `test_draft_nested_in` | `nested-in` | [nested](../cases/nested.yaml) | infra_1 |
| `test_draft_nested_not_in` | `nested-not-in` | [nested](../cases/nested.yaml) | infra_1, no_author, no_team |
| `test_draft_nested_gt` | `nested-gt` | [nested](../cases/nested.yaml) | no_team, search_3 |
| `test_draft_nested_eq_3_levels` | `nested-eq-3-levels` | [nested](../cases/nested.yaml) | search_1_berlin |
| `test_draft_nested_and` | `nested-and` | [nested](../cases/nested.yaml) | search_1_berlin |
| `test_draft_nested_eq_odd_shapes` | `nested-eq-odd-shapes` | [odd](../cases/odd.yaml) | search |
| `test_draft_nested_ne_odd_shapes` | `nested-ne-odd-shapes` | [odd](../cases/odd.yaml) | empty_author, string_author |
| `test_draft_in_empty_list` | `draft-in-empty-list` | [filterable](../cases/filterable.yaml) | [] |
| `test_draft_not_in_empty_list` | `draft-not-in-empty-list` | [filterable](../cases/filterable.yaml) | bar0, bar1, bar2, foo0, foo1, foo2, foobar0, foobar1, foobar2, missing0, missing1, missing2, ones0, ones1, ones2, zeros0, zeros1, zeros2 |
| `test_draft_and_empty` | `draft-and-empty` | [filterable](../cases/filterable.yaml) | bar0, bar1, bar2, foo0, foo1, foo2, foobar0, foobar1, foobar2, missing0, missing1, missing2, ones0, ones1, ones2, zeros0, zeros1, zeros2 |
| `test_draft_or_empty` | `draft-or-empty` | [filterable](../cases/filterable.yaml) | [] |
| `test_draft_not_empty` | `draft-not-empty` | [filterable](../cases/filterable.yaml) | [] |
| `test_draft_or_with_nested_and` | `or-with-nested-and` | [filterable](../cases/filterable.yaml) | bar0, bar1, bar2, foo0 |
| `test_draft_not_with_nested_or` | `not-with-nested-or` | [filterable](../cases/filterable.yaml) | foobar0, foobar1, foobar2, missing0, missing1, missing2, ones0, ones1, ones2, zeros0, zeros1, zeros2 |
| `test_draft_strong_comparison_equal` | `strong-comparison-equal` | [filterable](../cases/filterable.yaml) | foo0, foo1, foo2 |
| `test_draft_strong_and_operator` | `strong-and-operator` | [filterable](../cases/filterable.yaml) | foo0 |
| `test_draft_strong_not_operator` | `strong-not-operator` | [filterable](../cases/filterable.yaml) | bar0, bar1, bar2, foo1, foo2, foobar0, foobar1, foobar2, missing0, missing1, missing2, ones0, ones1, ones2, zeros0, zeros1, zeros2 |
| `test_draft_strong_comparison_less_than_with_iso_date` | `strong-comparison-less-than-with-iso-date` | [filterable](../cases/filterable.yaml) | foo0, foo1, foo2 |
