import { useEffect, useMemo, useRef, useState } from 'react'
import KeysPanel from './components/KeysPanel.jsx'
import ReviewRow from './components/ReviewRow.jsx'
import { hasApiKey } from './lib/anthropic.js'
import { readManuscriptFile } from './lib/manuscriptImport.js'
import { sourceFromPdf } from './lib/fullText.js'
import { ANTHROPIC_KEY_REQUIRED, checkRow, createSourceCache, importManuscript, paperKey } from './lib/pipeline.js'
import { isUncheckedSentence, needsAttention, parseReviewFile, rowsToCsv, serializeReview, setDecision, summarize, uncheckedSentenceCount } from './lib/review.js'
import { hasTypesafeKey } from './lib/typesafe.js'
import { countEvent } from './lib/usage.js'

const CHECK_CONCURRENCY = 4

const FILTERS = {
  all: () => true,
  attention: needsAttention,
  unreviewed: (row) => row.sentence && !row.review?.decision,
  abstractOnly: (row) => row.sentence && (row.sourceTier === 'abstract_only' || row.needsPdf),
}

const AUTOSAVE_KEY = 'citationverifier.session.v1'

// The table survives a reload (this tab only; gone when the tab closes).
function loadAutosave() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(AUTOSAVE_KEY) || 'null')
    return Array.isArray(saved?.rows) ? saved : null
  } catch {
    return null
  }
}

function download(name, text, type) {
  const url = URL.createObjectURL(new Blob([text], { type }))
  const a = Object.assign(document.createElement('a'), { href: url, download: name })
  a.click()
  URL.revokeObjectURL(url)
}

export default function App() {
  const [keysVersion, setKeysVersion] = useState(0)
  const [fileName, setFileName] = useState(() => loadAutosave()?.fileName || '')
  const [pasted, setPasted] = useState('')
  const [rows, setRows] = useState(() => loadAutosave()?.rows || [])
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [filter, setFilter] = useState('all')
  const [downloadNote, setDownloadNote] = useState('')
  const [resumeNote, setResumeNote] = useState('')
  const abortRef = useRef(null)
  const getSource = useMemo(() => createSourceCache(), [])

  useEffect(() => {
    try {
      sessionStorage.setItem(AUTOSAVE_KEY, JSON.stringify({ fileName, rows }))
    } catch {
      /* storage full or unavailable — the Save review file still works */
    }
  }, [fileName, rows])

  const canCheck = (hasApiKey() || hasTypesafeKey()) && keysVersion >= 0
  const summary = summarize(rows)
  const visible = rows.filter(FILTERS[filter])
  const baseName = (fileName || 'manuscript').replace(/\.[^.]+$/, '')

  function patchRow(next) {
    setRows((current) => current.map((row) => (row.id === next.id ? { ...next, review: row.review } : row)))
  }

  async function run(work) {
    setError('')
    setResumeNote('')
    setDownloadNote('')
    setBusy(true)
    abortRef.current = new AbortController()
    try {
      await work(abortRef.current.signal)
    } catch (err) {
      if (err?.name !== 'AbortError') setError(err?.message || 'Something went wrong.')
    } finally {
      setBusy(false)
      setStatus('')
    }
  }

  // Drop the table that is on screen before any new manuscript is read. A
  // saved review is the exception: it replaces the table only after the file
  // parses, so a bad .json leaves the current review in place.
  function beginNewManuscript(name) {
    setRows([])
    setFileName(name)
    setDownloadNote('')
    setResumeNote('')
    setError('')
    setStatus('Reading the manuscript…')
  }

  function importText(text, name) {
    beginNewManuscript(name)
    return run(async (signal) => {
      setStatus('Reading the manuscript…')
      const outcome = await importManuscript(text, {
        signal,
        onPhase: (phase) => setStatus(phase === 'references' ? 'Reading the reference list…' : 'Matching references to papers…'),
        onProgress: (done, total) => setStatus(`Matching references to papers… ${done}/${total}`),
      })
      setFileName(name)
      setRows(outcome.rows)
      countEvent('import')
    })
  }

  async function onFile(event) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    if (file.name.toLowerCase().endsWith('.json')) {
      try {
        const review = parseReviewFile(await file.text())
        setRows(review.rows)
        setFileName(review.fileName)
        setError('')
        setResumeNote('')
        setDownloadNote('')
        setStatus('')
      } catch (err) {
        setError(err.message)
      }
      return
    }
    beginNewManuscript(file.name)
    try {
      await importText(await readManuscriptFile(file), file.name)
    } catch (err) {
      setStatus('')
      setError(err.message)
    }
  }

  // Several rows at a time: each check is mostly waiting on a model, and rows
  // citing the same paper share one fetched source. Kept modest so PubMed's
  // 3-requests-a-second limit (without an NCBI key) is not tripped.
  function checkRows(targets) {
    countEvent('check')
    return run(async (signal) => {
      let done = 0
      const queue = [...targets]
      const worker = async () => {
        while (queue.length && !signal.aborted) {
          const target = queue.shift()
          patchRow(await checkRow(target, { getSource, signal }))
          done += 1
          setStatus(`Checking citations… ${done}/${targets.length}`)
        }
      }
      setStatus(`Checking citations… 0/${targets.length}`)
      await Promise.all(Array.from({ length: Math.min(CHECK_CONCURRENCY, targets.length) }, worker))
    })
  }

  // The reviewer's own PDF of a cited paper replaces its source, and every
  // sentence citing that paper is checked again against the full text.
  async function addPaperPdf(row, file) {
    setError('')
    try {
      getSource.set(row.paper, await sourceFromPdf(await file.arrayBuffer()))
    } catch (err) {
      setError(err?.message || 'That PDF could not be read.')
      return
    }
    const key = paperKey(row.paper)
    await checkRows(rows.filter((candidate) => candidate.sentence && candidate.paper && paperKey(candidate.paper) === key))
  }

  function onKeysSaved() {
    setKeysVersion((v) => v + 1)
    if (hasApiKey() && error === ANTHROPIC_KEY_REQUIRED) {
      setError('')
      setResumeNote('Anthropic key saved. Upload the manuscript again.')
    }
  }

  function saveReview() {
    const name = `${baseName}.review.json`
    download(name, serializeReview({ fileName, rows }), 'application/json')
    setDownloadNote(`Downloaded ${name}. It is a file on this computer (your downloads folder), and it was not uploaded. To open this review again, use Upload and choose that file.`)
  }

  const unchecked = uncheckedSentenceCount(rows)
  const anthropicMissing = !hasApiKey()
  const bannerError = error && error !== ANTHROPIC_KEY_REQUIRED ? error : ''
  const uncheckedTitle = !canCheck
    ? 'Add an API key first'
    : summary.unmatchedSentences > 0
      ? `${unchecked} citing ${unchecked === 1 ? 'sentence has' : 'sentences have'} a matched paper and no result yet. ${summary.unmatchedSentences} citing ${summary.unmatchedSentences === 1 ? 'sentence cites' : 'sentences cite'} a reference that was not matched, so ${summary.unmatchedSentences === 1 ? 'it is' : 'they are'} counted separately above.`
      : `${unchecked} citing ${unchecked === 1 ? 'sentence has' : 'sentences have'} a matched paper and no result yet`

  return (
    <main className="mx-auto max-w-5xl space-y-5 px-4 py-8">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Paper Trellis: <span className="text-teal-700 dark:text-teal-400">Verify</span></h1>
        <p className="mt-1 text-sm text-stone-600 dark:text-stone-400">
          Does each paper support the sentence that cites it? Compare claims with source passages and record your own verdict.
        </p>
      </header>

      <section aria-labelledby="desktop-plugin" className="flex flex-col gap-3 rounded-lg border border-teal-200 bg-teal-50 p-4 sm:flex-row sm:items-center sm:justify-between sm:gap-5 dark:border-teal-900 dark:bg-teal-950/40">
        <div>
          <h2 id="desktop-plugin" className="font-semibold text-teal-950 dark:text-teal-100">Use Verify in ChatGPT</h2>
          <p className="mt-1 text-sm text-stone-700 dark:text-stone-300">
            The free desktop plugin uses your OpenAI session. No separate API keys needed.
          </p>
          <p className="mt-1 text-xs text-stone-600 dark:text-stone-400">
            Requires a compatible desktop setup. Your plan limits apply.{' '}
            <a className="font-medium text-teal-800 underline underline-offset-2 dark:text-teal-300" href="https://github.com/MarissaFamularo/citation-verifier/blob/verify-v0.3.5/plugins/README.md" target="_blank" rel="noreferrer">How to install</a>
          </p>
        </div>
        <a className="btn btn-primary shrink-0 justify-center gap-2 py-2" href="https://github.com/MarissaFamularo/citation-verifier/releases/download/verify-v0.3.5/paper-trellis-verify-0.3.5-desktop.zip" rel="noreferrer">
          <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4" />
          </svg>
          Download plugin <span className="text-xs text-teal-100">ZIP · 0.3.5</span>
        </a>
      </section>

      <h2 className="mb-2 font-semibold">Check citations in your browser</h2>
      <KeysPanel onChange={onKeysSaved} anthropicError={error === ANTHROPIC_KEY_REQUIRED ? error : ''} />

      <section className="panel space-y-3 p-4">
        <p className="label">Manuscript</p>
        <div className="flex flex-wrap items-center gap-2">
          <label className={`btn btn-primary ${busy ? 'pointer-events-none opacity-50' : ''}`}>
            Upload .docx, .pdf, .txt, or a saved review (.json)
            <input type="file" className="hidden" accept=".docx,.pdf,.txt,.md,.json,text/plain,application/json,application/pdf" onChange={onFile} disabled={busy} />
          </label>
          <button
            className="btn"
            disabled={busy}
            onClick={async () => {
              beginNewManuscript('sample-manuscript.txt')
              try {
                await importText(await (await fetch('/sample-manuscript.txt')).text(), 'sample-manuscript.txt')
              } catch (err) {
                setStatus('')
                setError(err.message)
              }
            }}
          >Try a sample (one citation is deliberately wrong)</button>
          {fileName && <span className="text-sm text-stone-600 dark:text-stone-400">{fileName}</span>}
        </div>
        <details>
          <summary className="cursor-pointer text-sm text-stone-600 dark:text-stone-400">…or paste the manuscript text (from Word — text copied out of a PDF loses its citation numbers; upload the PDF instead)</summary>
          <textarea className="field mt-2 h-32" value={pasted} onChange={(e) => setPasted(e.target.value)} placeholder="Full text including the References section" />
          <button className="btn mt-2" disabled={busy || !pasted.trim()} onClick={() => importText(pasted, 'pasted-manuscript.txt')}>Read pasted text</button>
        </details>
        {anthropicMissing && error !== ANTHROPIC_KEY_REQUIRED && !resumeNote && (
          <p className="text-sm text-amber-900 dark:text-amber-200">
            References that do not print a DOI or PMID are read by Claude. Add an Anthropic key in the panel above before uploading a manuscript that has any — otherwise the upload stops before a table is built.
          </p>
        )}
        {error === ANTHROPIC_KEY_REQUIRED && (
          <p className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200" role="alert">
            {error} The key fields are just above. After you save a key, upload the manuscript again.
          </p>
        )}
        {resumeNote && <p className="text-sm text-teal-800 dark:text-teal-300" role="status">{resumeNote}</p>}
        <p className="text-xs text-stone-500">
          Nothing about you or your manuscript is stored by this site; it keeps only an anonymous count of visits and checks. The manuscript is read in your browser; citing sentences and passages from the cited papers are sent to Anthropic and TypeSafe under your own keys (TypeSafe requests are relayed through this site's host, which keeps nothing). Check a journal's confidentiality rules before using this on a manuscript under peer review.
        </p>
      </section>

      {(status || bannerError) && (
        <div className={`panel flex items-center justify-between p-3 text-sm ${bannerError ? 'border-red-300 text-red-700 dark:border-red-900 dark:text-red-300' : ''}`}>
          <span>{bannerError || status}</span>
          {busy && <button className="btn" onClick={() => abortRef.current?.abort()}>Stop</button>}
        </div>
      )}

      {rows.length > 0 && (
        <section className="space-y-3">
          {summary.unreadable > 0 && (
            <div className="panel border-amber-300 p-3 text-sm text-amber-900 dark:border-amber-800 dark:text-amber-200">
              {summary.unreadable} of {new Set(rows.map((row) => row.refNumber)).size} references could not be read reliably from this file
              (for example, a multi-column reference list read out of order). They were not matched to any paper and are marked below —
              check them by hand, or upload the .docx instead.
            </div>
          )}
          {summary.unmatched > 0 && (
            <div className="panel border-amber-500 bg-amber-50 p-3 text-sm text-amber-950 dark:border-amber-600 dark:bg-amber-950/40 dark:text-amber-100" role="status">
              <p className="font-medium">
                {summary.unmatched === 1 ? '1 reference was' : `${summary.unmatched} references were`} not matched to any paper
                {summary.unmatchedSentences > 0 && ` (${summary.unmatchedSentences === 1 ? '1 citing sentence' : `${summary.unmatchedSentences} citing sentences`})`}.
              </p>
              <p className="mt-1">
                {summary.unmatchedSentences > 0
                  ? 'Those citing sentences have no model verdict, because there was no source to check them against.'
                  : 'Nothing in the text cites them.'}
                {' '}
                This is a finding to resolve by hand. It may be a misprinted reference, a paper PubMed and OpenAlex do not carry, or a citation with no real paper behind it. Each one is marked in the table and in the CSV export.
              </p>
            </div>
          )}
          {summary.lookupFailed > 0 && (
            <div className="panel border-amber-300 p-3 text-sm text-amber-900 dark:border-amber-800 dark:text-amber-200" role="status">
              {summary.lookupFailed === 1 ? '1 reference could not be looked up' : `${summary.lookupFailed} references could not be looked up`} because the search failed. That is marked on the row. Upload the manuscript again to retry.
            </div>
          )}
          <div className="panel flex flex-wrap items-center gap-2 p-3 text-sm">
            <span className="mr-auto">
              {summary.sentences} citing sentences · {summary.checked} checked ({rows.filter((row) => row.sourceTier === 'full_text').length} on full text)
              {summary.unmatched > 0 && ` · ${summary.unmatched} not matched to a paper`}
              {summary.lookupFailed > 0 && ` · ${summary.lookupFailed} lookup failed`}
              {` · ${summary.reviewed} reviewed`}
              {summary.uncited > 0 && ` · ${summary.uncited} references never cited in the text`}
            </span>
            <select className="field w-auto" value={filter} onChange={(e) => setFilter(e.target.value)}>
              <option value="all">Show all</option>
              <option value="attention">Needs attention</option>
              <option value="unreviewed">Not yet reviewed</option>
              <option value="abstractOnly">Checked on abstract only</option>
            </select>
            {unchecked > 0 && (
              <button className="btn btn-primary" disabled={busy || !canCheck} title={uncheckedTitle} onClick={() => checkRows(rows.filter(isUncheckedSentence))}>
                Check all unchecked sentences ({unchecked})
              </button>
            )}
            <button
              className="btn"
              title="Downloads a JSON file of this review to your computer. Nothing is uploaded. Choose that file from Upload later to open the review again."
              onClick={saveReview}
            >Save review (.json)</button>
            <button className="btn" onClick={() => download(`${baseName}.citations.csv`, rowsToCsv(rows), 'text/csv')}>Export CSV</button>
          </div>
          {downloadNote && <p className="text-sm text-teal-800 dark:text-teal-300" role="status">{downloadNote}</p>}
          {visible.map((row) => (
            <ReviewRow
              key={row.id}
              row={row}
              busy={busy}
              canCheck={canCheck}
              getSource={getSource}
              onCheck={() => { getSource.forget(row.paper); return checkRows([row]) }}
              onAddPdf={(file) => addPaperPdf(row, file)}
              onDecision={(change) => setRows((current) => current.map((r) => (r.id === row.id ? setDecision(r, change) : r)))}
            />
          ))}
          {!visible.length && <p className="text-sm text-stone-500">Nothing matches this filter.</p>}
        </section>
      )}
      <footer className="border-t border-stone-200 pt-4 text-xs text-stone-500 dark:border-stone-800">
        Part of <a className="underline" href="https://papertrellis.com" target="_blank" rel="noreferrer">Paper Trellis</a>, which tracks research projects from idea to publication
        {' · '}Built by <a className="underline" href="https://www.marissafamularo.com" target="_blank" rel="noreferrer">Marissa Famularo</a>
        {' · '}<a className="underline" href="https://github.com/MarissaFamularo/citation-verifier" target="_blank" rel="noreferrer">Source on GitHub</a>
        {' · '}Model verdicts are a triage aid, not a finding.
      </footer>
    </main>
  )
}
