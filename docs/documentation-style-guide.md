# Documentation style guide

This guide covers the documents this fork maintains, which
`docs/contents.md` lists. Upstream's documents keep upstream's style.

## Language

- Write British English with Oxford spelling: `-ize` endings, and `-our` and
  `-re` words such as "colour" and "centre".
- Keep commands, file names and API identifiers as the software spells them.
- Avoid first and second person pronouns.

## Structure

- Give each document one title, then headings in order without skipping levels.
- Explain what a reader needs first, and show a working example early.
- Add each new document to `docs/contents.md`, under its topic.

## Markdown

Upstream's tests check every Markdown file in the repository, so these rules
are not optional.

- Use reference-style links, with the definitions sorted at the end of the
  file. Inline links fail the tests.
- Run `prettier --check` on changed documents.
- Give every fenced code block a language identifier.
- Use `-` for bulleted lists.
