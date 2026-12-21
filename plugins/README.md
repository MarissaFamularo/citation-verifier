# Paper Trellis: Verify

[**Download the free desktop plugin · v0.3.5**](https://github.com/MarissaFamularo/citation-verifier/releases/download/verify-v0.3.5/paper-trellis-verify-0.3.5-desktop.zip) · [Browse the code](citation-verifier) · [Release notes](https://github.com/MarissaFamularo/citation-verifier/releases/tag/verify-v0.3.5)

Does each source support the sentence that cites it? Verify shows both passages side by side, checks quotations and numbers, and flags disagreements. It tells you when only an abstract was available. Keep your notes in a copy of the CSV.

The **desktop plugin** uses your OpenAI session. No separate API keys are needed. Your plan, workspace permissions and usage limits still apply. The [browser checker](https://verify.papertrellis.com) uses your own Anthropic or TypeSafe keys. [Paper Trellis](https://papertrellis.com) is the separate research site.

## Install the desktop plugin

1. Download **paper-trellis-verify-0.3.5-desktop.zip** above. Keep it zipped. The automatic GitHub source archives contain the entire website and will not work as plugins.
2. If your account supports [personal plugin imports](https://help.openai.com/en/articles/20001256-plugins-in-chatgpt), open **Plugins** on ChatGPT web, choose **Add ZIP file**, and select the downloaded ZIP. Review the source and permissions before installing.
3. Open a local desktop session and select **Paper Trellis: Verify**. Attach a paper you have permission to process and try the prompt below.

> Check the first five cited sentences. Show each claim beside the passage from its source, say how much of each paper you could read, and flag anything I should review.

The desktop environment must provide Python 3.10+, a writable folder, fresh reviewer subagents and network access for online lookup. Selectable PDFs need Poppler’s `pdftotext`. You can also use DOCX, Markdown or plain text. If the session cannot start reviewers, Verify can still map citations and leave judgments pending. Imported copies need manual updates.

### Codex alternative

If you have the Codex CLI, install from this repository's pinned marketplace. This route was tested in a clean profile. ChatGPT ZIP import depends on your account and has not been independently verified for this build.

```sh
codex plugin marketplace add MarissaFamularo/citation-verifier --ref verify-v0.3.5
codex plugin add citation-verifier@paper-trellis-verify
```

### Privacy and limitations

Manuscript and source text are processed in your OpenAI session. Public paper services may receive identifiers or search terms. Local exports and reviewer records contain passages from the documents. Check confidentiality rules before using unpublished material. Two AI reviews can share errors. Confirm important findings against the full source.

### Build and verify

Run `python3 -B plugins/build.py` from the repository root. It packages only the plugin, runs the offline tests against the unpacked ZIP, and places the archive in this directory. No website build, credentials or manuscript files are required.

The released ZIP has SHA-256 `f0b540332a4a817ec9bcc87caff74444f784da568b3946c06a44ccffdc08ef58`. [MIT license](citation-verifier/LICENSE).
