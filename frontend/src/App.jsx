import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowUp, BookOpen, Check, ChevronRight, Download, FileText, KeyRound,
  FileUp, LoaderCircle, Pencil, Plus, RefreshCcw, Settings2, ShieldCheck, X,
} from 'lucide-react';
import {
  analyseTenderIntake,
  analyseTenderPdf,
  downloadTenderPdf,
  fetchTenderConfig,
  generateTender,
  validateTenderDetails,
} from './lib/api';

const WELCOME_MESSAGE = {
  role: 'assistant',
  text: 'Tell me what your organisation needs to procure. Include whatever you already know — you do not need to format it.',
  questions: [],
};

const EXAMPLES = [
  '50 desktop computers for a government college',
  'Two-year housekeeping contract for a hospital',
  'Supply and installation of laboratory equipment',
];

const GROUPS = [
  { title: 'Buyer', keys: ['buyer_organisation', 'department', 'office', 'contact_email'] },
  { title: 'Requirement', keys: ['tender_title', 'procurement_type', 'category', 'scope', 'quantity', 'contract_period', 'delivery_period'] },
  { title: 'Schedule & value', keys: ['delivery_location', 'estimated_value', 'bid_end_datetime'] },
  { title: 'Controls', keys: ['technical_requirements', 'eligibility_criteria', 'required_documents', 'payment_terms', 'emd', 'performance_security', 'evaluation_method', 'special_terms'] },
];

function FieldEditor({ fieldKey, definition, value, onChange }) {
  const longField = ['scope', 'technical_requirements', 'eligibility_criteria', 'required_documents', 'special_terms'].includes(fieldKey);
  const common = {
    value: value || '',
    placeholder: definition?.question || '',
    onChange: event => onChange(fieldKey, event.target.value),
  };
  return (
    <label className="review-field">
      <span>{definition?.label || fieldKey}</span>
      {fieldKey === 'procurement_type' ? (
        <select {...common}>
          <option value="">Select type</option>
          <option value="Goods">Goods</option>
          <option value="Services">Services</option>
          <option value="Works">Works</option>
        </select>
      ) : longField ? <textarea {...common} rows={3} /> : <input {...common} />}
    </label>
  );
}

function ReviewSheet({ open, config, details, onClose, onSave }) {
  const [draft, setDraft] = useState(details);
  useEffect(() => { if (open) setDraft(details); }, [open, details]);
  if (!open) return null;
  const update = (key, value) => setDraft(current => ({ ...current, [key]: value }));
  return (
    <div className="sheet-backdrop" role="presentation" onMouseDown={onClose}>
      <section className="review-sheet" role="dialog" aria-modal="true" aria-label="Review tender details" onMouseDown={event => event.stopPropagation()}>
        <header className="sheet-header">
          <div>
            <span className="eyebrow">Working brief</span>
            <h2>Review the captured details</h2>
            <p>Correct anything that was misunderstood. Empty optional fields can be completed later.</p>
          </div>
          <button className="icon-button" onClick={onClose} aria-label="Close"><X size={19} /></button>
        </header>
        <div className="sheet-body">
          {GROUPS.map(group => (
            <fieldset key={group.title}>
              <legend>{group.title}</legend>
              <div className="field-grid">
                {group.keys.map(key => (
                  <FieldEditor key={key} fieldKey={key} definition={config?.fields?.[key]} value={draft[key]} onChange={update} />
                ))}
              </div>
            </fieldset>
          ))}
        </div>
        <footer className="sheet-footer">
          <button className="button secondary" onClick={onClose}>Cancel</button>
          <button className="button primary" onClick={() => onSave(draft)}>Save brief</button>
        </footer>
      </section>
    </div>
  );
}

function KeyDialog({ open, currentKey, serverConfigured, onClose, onSave }) {
  const [value, setValue] = useState(currentKey);
  useEffect(() => { if (open) setValue(currentKey); }, [open, currentKey]);
  if (!open) return null;
  return (
    <div className="sheet-backdrop" role="presentation" onMouseDown={onClose}>
      <section className="key-dialog" role="dialog" aria-modal="true" aria-label="Gemini connection" onMouseDown={event => event.stopPropagation()}>
        <header>
          <div className="key-mark"><KeyRound size={20} /></div>
          <div>
            <span className="eyebrow">Model connection</span>
            <h2>Connect Gemini</h2>
          </div>
          <button className="icon-button" onClick={onClose} aria-label="Close"><X size={18} /></button>
        </header>
        {serverConfigured ? (
          <div className="connection-confirmed"><Check size={17} /> A Gemini key is already configured on the server.</div>
        ) : (
          <>
            <label className="key-input-label">
              Gemini API key
              <input type="password" value={value} onChange={event => setValue(event.target.value)} placeholder="AIza…" autoComplete="off" />
            </label>
            <p className="privacy-note">The key is kept in this browser and sent only to your own DocuSync backend. It is never written to the tender or reference index.</p>
          </>
        )}
        <footer>
          {!serverConfigured && currentKey && <button className="text-button danger" onClick={() => { setValue(''); onSave(''); }}>Remove key</button>}
          <span />
          <button className="button secondary" onClick={onClose}>Cancel</button>
          {!serverConfigured && <button className="button primary" onClick={() => onSave(value.trim())} disabled={!value.trim()}>Save connection</button>}
        </footer>
      </section>
    </div>
  );
}

function BriefPanel({ details, config, missing, completion, onReview, onReset }) {
  const captured = Object.entries(details).filter(([, value]) => value);
  return (
    <aside className="brief-panel">
      <div className="panel-heading">
        <div>
          <span className="eyebrow">Working brief</span>
          <h2>Requirement details</h2>
        </div>
        <button className="icon-button small" onClick={onReview} title="Edit details"><Pencil size={15} /></button>
      </div>
      <div className="completion-block">
        <div className="completion-row"><span>Readiness</span><strong>{completion}%</strong></div>
        <div className="progress-track"><span style={{ width: `${completion}%` }} /></div>
        <p>{missing.length ? `${missing.length} required detail${missing.length === 1 ? '' : 's'} remaining` : 'Ready to prepare a draft'}</p>
      </div>
      <div className="brief-list">
        {captured.length ? captured.slice(0, 10).map(([key, value]) => (
          <div className="brief-item" key={key}>
            <span>{config?.fields?.[key]?.label || key}</span>
            <p>{value}</p>
          </div>
        )) : (
          <div className="brief-empty">
            <Plus size={18} />
            <p>Your confirmed details will appear here as you describe the requirement.</p>
          </div>
        )}
      </div>
      {captured.length > 10 && <button className="text-button" onClick={onReview}>View all {captured.length} details</button>}
      <div className="panel-actions">
        <button className="button secondary full" onClick={onReview}><Pencil size={15} /> Review brief</button>
        {captured.length > 0 && <button className="text-button muted" onClick={onReset}><RefreshCcw size={13} /> Start over</button>}
      </div>
    </aside>
  );
}

function Conversation({ messages, input, setInput, sending, uploading, source, keyConnected, onSend, onPdf, onExample, inputRef, fileRef, onConnect, onReview, ready, generating, onGenerate }) {
  const bottomRef = useRef(null);
  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: 'smooth' }); }, [messages, sending, uploading]);
  return (
    <section className="conversation-panel">
      <header className="conversation-header">
        <div>
          <span className="eyebrow">Guided intake</span>
          <h1>Describe the requirement</h1>
        </div>
        <div className="intake-actions">
          {source && <span className="source-state" title={source.filename}><FileText size={13} /> {source.filename}</span>}
          <input ref={fileRef} className="visually-hidden" type="file" accept=".pdf,application/pdf" onChange={onPdf} />
          <button className="button secondary pdf-button" type="button" onClick={() => fileRef.current?.click()} disabled={sending || uploading}>
            {uploading ? <LoaderCircle size={14} className="spin" /> : <FileUp size={14} />}
            {uploading ? 'Reading PDF…' : 'Start from PDF'}
          </button>
          <span className="saved-state"><Check size={13} /> Saved locally</span>
        </div>
        <button className="button secondary mobile-review" onClick={onReview}><Pencil size={14} /> Brief</button>
        {ready && <button className="button primary mobile-generate" onClick={onGenerate} disabled={generating}>{generating ? <LoaderCircle size={14} className="spin" /> : <FileText size={14} />} Draft</button>}
      </header>
      <div className="conversation-scroll">
        {!keyConnected && (
          <div className="connection-notice">
            <KeyRound size={19} />
            <div><strong>Connect Gemini for conversational intake</strong><p>You can also complete the working brief manually. The reference library always stays local.</p></div>
            <button className="button secondary" onClick={onConnect}>Connect</button>
          </div>
        )}
        {messages.map((message, index) => (
          <article className={`message ${message.role}`} key={`${message.role}-${index}`}>
            <div className="message-speaker">{message.role === 'assistant' ? 'Tender desk' : 'You'}</div>
            <div className="message-copy">{message.text}</div>
            {message.questions?.length > 0 && (
              <div className="question-list">
                {message.questions.map((question, qIndex) => (
                  <div className="question-row" key={question.field}>
                    <span>{String(qIndex + 1).padStart(2, '0')}</span>
                    <p>{question.question}</p>
                  </div>
                ))}
              </div>
            )}
          </article>
        ))}
        {messages.length === 1 && (
          <div className="example-block">
            <div className="start-options">
              <span>Start with a short description, or upload a searchable PDF brief</span>
              <button type="button" className="inline-upload" onClick={() => fileRef.current?.click()} disabled={uploading}>
                <FileUp size={14} /> Choose PDF
              </button>
            </div>
            <span>Try an example</span>
            {EXAMPLES.map(example => (
              <button key={example} onClick={() => onExample(example)}>{example}<ChevronRight size={14} /></button>
            ))}
          </div>
        )}
        {(sending || uploading) && <div className="thinking-line"><LoaderCircle size={15} className="spin" /> {uploading ? 'Reading the PDF and checking what is missing…' : 'Reading your requirement…'}</div>}
        <div ref={bottomRef} />
      </div>
      <form className="composer" onSubmit={onSend}>
        <textarea
          ref={inputRef}
          value={input}
          onChange={event => setInput(event.target.value)}
          onKeyDown={event => {
            if (event.key === 'Enter' && !event.shiftKey) {
              event.preventDefault();
              onSend(event);
            }
          }}
          placeholder="Describe what you need, quantities, dates, specifications…"
          rows={3}
          disabled={sending || uploading}
        />
        <div className="composer-footer">
          <span>Enter to send · Shift + Enter for a new line</span>
          <button type="submit" className="send-button" disabled={!input.trim() || sending || uploading || !keyConnected} aria-label="Send">
            {sending ? <LoaderCircle size={17} className="spin" /> : <ArrowUp size={18} />}
          </button>
        </div>
      </form>
    </section>
  );
}

function BidderResponseSchedules({ schedules }) {
  if (!schedules?.length) return null;
  return (
    <section className="annexure-shell">
      <div className="annexure-title">Bidder Response Schedules</div>
      <p>Complete all mandatory fields marked with an asterisk (*) and submit these schedules with the tender response.</p>
      {schedules.map(schedule => (
        <section className="annexure-section" key={schedule.title}>
          <h4>{schedule.title}</h4>
          {schedule.note && <p>{schedule.note}</p>}
          <div className="annexure-table-wrap">
            <table>
              <thead><tr>{schedule.columns.map(column => <th key={column}>{column}</th>)}</tr></thead>
              <tbody>
                {schedule.rows.map((row, rowIndex) => (
                  <tr key={`${schedule.title}-${rowIndex}`}>
                    {row.map((value, columnIndex) => <td key={columnIndex}>{value || '\u00a0'}</td>)}
                  </tr>
                ))}
                {(schedule.summary_rows || []).map(label => (
                  <tr className="annexure-summary" key={label}>
                    <td colSpan={schedule.columns.length - 1}>{label}</td><td>&nbsp;</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {schedule.official_use && <p className="official-use"><strong>For Official Use Only:</strong><br />{schedule.official_use}</p>}
        </section>
      ))}
    </section>
  );
}

function DocumentPreview({ tender, generating, ready, retrieval, onGenerate, onDownload, downloading }) {
  return (
    <aside className="preview-panel">
      <div className="panel-heading preview-heading">
        <div>
          <span className="eyebrow">Document preview</span>
          <h2>{tender ? 'Tender draft' : 'Not generated'}</h2>
        </div>
        {tender && <button className="icon-button small" onClick={onDownload} title="Download PDF" disabled={downloading}><Download size={16} /></button>}
      </div>
      {!tender ? (
        <div className="preview-empty">
          <div className="paper-stack"><FileText size={25} /></div>
          <h3>Your draft will appear here</h3>
          <p>Complete the required details first. The system will retrieve relevant patterns from the reference library before drafting.</p>
          <button className="button primary full" onClick={onGenerate} disabled={!ready || generating}>
            {generating ? <LoaderCircle size={16} className="spin" /> : <FileText size={16} />}
            {generating ? 'Preparing draft…' : 'Prepare tender draft'}
          </button>
          {!ready && <span className="button-hint">Complete the brief to enable drafting</span>}
        </div>
      ) : (
        <div className="document-wrap">
          <div className="document-sheet">
            <div className="document-meta">
              <span>{tender.reference_number}</span>
              <strong>{tender.status_label}</strong>
            </div>
            <div className="document-kicker">BID DOCUMENT</div>
            <h3>{tender.document_title}</h3>
            <p className="document-summary">{tender.executive_summary}</p>
            {(tender.sections || []).map(section => (
              <section className="document-section" key={section.heading}>
                <h4>{section.heading}</h4>
                {section.introduction && <p>{section.introduction}</p>}
                {section.rows?.length > 0 && (
                  <div className="document-table">
                    {section.rows.map((row, index) => (
                      <div className="document-row" key={`${row.label}-${index}`}>
                        <span>{row.label}</span><p>{row.value}</p>
                      </div>
                    ))}
                  </div>
                )}
                {section.clauses?.length > 0 && (
                  <ol>{section.clauses.map((clause, index) => <li key={index}>{clause}</li>)}</ol>
                )}
              </section>
            ))}
            <BidderResponseSchedules schedules={tender.bidder_response_schedules} />
          </div>
          <div className="retrieval-note">
            <BookOpen size={15} />
            <span>Grounded with {retrieval?.matches || 0} excerpts across {retrieval?.categories?.length || 0} reference categor{retrieval?.categories?.length === 1 ? 'y' : 'ies'}</span>
          </div>
          <button className="button primary full" onClick={onDownload} disabled={downloading}>
            {downloading ? <LoaderCircle size={16} className="spin" /> : <Download size={16} />}
            {downloading ? 'Creating PDF…' : 'Download review PDF'}
          </button>
        </div>
      )}
    </aside>
  );
}

export default function App() {
  const [config, setConfig] = useState(null);
  const [apiKey, setApiKey] = useState(() => localStorage.getItem('tenderdesk_gemini_key') || '');
  const [keyOpen, setKeyOpen] = useState(false);
  const [reviewOpen, setReviewOpen] = useState(false);
  const [details, setDetails] = useState(() => {
    try { return JSON.parse(localStorage.getItem('tenderdesk_brief') || '{}'); }
    catch { return {}; }
  });
  const [messages, setMessages] = useState([WELCOME_MESSAGE]);
  const [input, setInput] = useState('');
  const [missing, setMissing] = useState([]);
  const [completion, setCompletion] = useState(0);
  const [ready, setReady] = useState(false);
  const [sending, setSending] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [pdfSource, setPdfSource] = useState(null);
  const [generating, setGenerating] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [tender, setTender] = useState(null);
  const [retrieval, setRetrieval] = useState(null);
  const [notice, setNotice] = useState('');
  const inputRef = useRef(null);
  const fileRef = useRef(null);

  useEffect(() => {
    fetchTenderConfig()
      .then(async loadedConfig => {
        setConfig(loadedConfig);
        const initialValidation = await validateTenderDetails(details);
        setDetails(initialValidation.details);
        setMissing(initialValidation.missing_fields);
        setCompletion(initialValidation.completion_percent);
        setReady(initialValidation.ready);
      })
      .catch(error => setNotice(error.message));
  }, []);

  useEffect(() => {
    localStorage.setItem('tenderdesk_brief', JSON.stringify(details));
  }, [details]);

  const keyConnected = Boolean(apiKey || config?.gemini_configured);
  const corpus = config?.reference_library;
  const activeStage = tender ? 3 : ready ? 2 : 1;
  const steps = useMemo(() => [
    { number: 1, label: 'Brief' },
    { number: 2, label: 'Draft' },
    { number: 3, label: 'Review' },
  ], []);

  const saveKey = value => {
    setApiKey(value);
    if (value) localStorage.setItem('tenderdesk_gemini_key', value);
    else localStorage.removeItem('tenderdesk_gemini_key');
    setKeyOpen(false);
    setTimeout(() => inputRef.current?.focus(), 50);
  };

  const submitMessage = async event => {
    event?.preventDefault?.();
    const message = input.trim();
    if (!message || sending) return;
    if (!keyConnected) { setKeyOpen(true); return; }
    setInput('');
    setMessages(current => [...current, { role: 'user', text: message, questions: [] }]);
    setSending(true);
    setNotice('');
    try {
      const result = await analyseTenderIntake(message, details, apiKey);
      setDetails(result.details);
      setMissing(result.missing_fields);
      setCompletion(result.completion_percent);
      setReady(result.ready);
      setTender(null);
      setMessages(current => [...current, {
        role: 'assistant',
        text: result.assistant_message,
        questions: result.questions,
      }]);
      if (result.warning) setNotice(result.warning);
    } catch (error) {
      setMessages(current => [...current, { role: 'assistant', text: `I could not process that answer: ${error.message}`, questions: [] }]);
    } finally {
      setSending(false);
    }
  };

  const uploadPdf = async event => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file || uploading) return;
    if (!keyConnected) { setKeyOpen(true); return; }
    const maxMb = config?.pdf_intake?.max_size_mb || 10;
    if (file.size > maxMb * 1024 * 1024) {
      setNotice(`Choose a PDF smaller than ${maxMb} MB.`);
      return;
    }
    setMessages(current => [...current, {
      role: 'user',
      text: `Use “${file.name}” as the starting brief.`,
      questions: [],
    }]);
    setUploading(true);
    setNotice('');
    try {
      const result = await analyseTenderPdf(file, details, apiKey);
      setDetails(result.details);
      setMissing(result.missing_fields);
      setCompletion(result.completion_percent);
      setReady(result.ready);
      setTender(null);
      setRetrieval(null);
      setPdfSource(result.source);
      setMessages(current => [...current, {
        role: 'assistant',
        text: result.assistant_message,
        questions: result.questions,
      }]);
      if (result.warning) setNotice(result.warning);
    } catch (error) {
      setMessages(current => [...current, {
        role: 'assistant',
        text: `I could not use that PDF: ${error.message}`,
        questions: [],
      }]);
    } finally {
      setUploading(false);
    }
  };

  const saveBrief = async updated => {
    setReviewOpen(false);
    setNotice('');
    try {
      const result = await validateTenderDetails(updated);
      setDetails(result.details);
      setMissing(result.missing_fields);
      setCompletion(result.completion_percent);
      setReady(result.ready);
      setTender(null);
      setMessages(current => [...current, {
        role: 'assistant',
        text: result.ready ? 'The edited brief is complete and ready for drafting.' : 'I saved those changes. These are the remaining required details.',
        questions: result.questions,
      }]);
    } catch (error) { setNotice(error.message); }
  };

  const prepareDraft = async () => {
    if (!ready || generating) return;
    setGenerating(true);
    setNotice('');
    try {
      const result = await generateTender(details, apiKey);
      setTender(result.tender);
      setRetrieval(result.retrieval);
      if (result.warning) setNotice(`Gemini was unavailable, so a safe template draft was created. ${result.warning}`);
    } catch (error) { setNotice(error.message); }
    finally { setGenerating(false); }
  };

  const downloadPdf = async () => {
    if (!tender || downloading) return;
    setDownloading(true);
    try {
      const blob = await downloadTenderPdf(tender);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `${(tender.document_title || 'tender-draft').replace(/[^a-z0-9]+/gi, '-').toLowerCase()}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (error) { setNotice(error.message); }
    finally { setDownloading(false); }
  };

  const reset = () => {
    if (!window.confirm('Start a new tender? The current brief and draft will be cleared.')) return;
    setDetails({}); setMessages([WELCOME_MESSAGE]); setMissing([]); setCompletion(0); setReady(false);
    setTender(null); setRetrieval(null); setNotice(''); setInput('');
    setPdfSource(null);
    localStorage.removeItem('tenderdesk_brief');
  };

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand-block">
          <div className="brand-mark">TD</div>
          <div><strong>TenderDesk</strong><span>Procurement drafting workspace</span></div>
        </div>
        <nav className="step-nav" aria-label="Tender progress">
          {steps.map(step => (
            <div className={`step ${activeStage === step.number ? 'active' : ''} ${activeStage > step.number ? 'complete' : ''}`} key={step.number}>
              <span>{activeStage > step.number ? <Check size={13} /> : step.number}</span>{step.label}
            </div>
          ))}
        </nav>
        <div className="header-actions">
          <div className={`corpus-status ${corpus?.ready ? 'ready' : ''}`}>
            <BookOpen size={14} />
            <span>{corpus?.ready ? `${corpus.documents} references ready` : 'Reference library unavailable'}</span>
          </div>
          <button className="icon-button" onClick={() => setKeyOpen(true)} title="Connection settings"><Settings2 size={18} /></button>
        </div>
      </header>

      {notice && <div className="notice-bar"><ShieldCheck size={15} /><span>{notice}</span><button onClick={() => setNotice('')}><X size={14} /></button></div>}

      <main className="workspace-grid">
        <BriefPanel details={details} config={config} missing={missing} completion={completion} onReview={() => setReviewOpen(true)} onReset={reset} />
        <Conversation
          messages={messages} input={input} setInput={setInput} sending={sending} uploading={uploading} source={pdfSource}
          keyConnected={keyConnected} onSend={submitMessage} onExample={example => { setInput(example); inputRef.current?.focus(); }}
          onPdf={uploadPdf} inputRef={inputRef} fileRef={fileRef} onConnect={() => setKeyOpen(true)} onReview={() => setReviewOpen(true)}
          ready={ready} generating={generating} onGenerate={prepareDraft}
        />
        <DocumentPreview tender={tender} generating={generating} ready={ready} retrieval={retrieval} onGenerate={prepareDraft} onDownload={downloadPdf} downloading={downloading} />
      </main>

      <footer className="app-footer">
        <span><ShieldCheck size={13} /> Drafting aid — authorised review is required before publication</span>
        <span>{config?.model || 'Gemini'} · local reference retrieval</span>
      </footer>

      <ReviewSheet open={reviewOpen} config={config} details={details} onClose={() => setReviewOpen(false)} onSave={saveBrief} />
      <KeyDialog open={keyOpen} currentKey={apiKey} serverConfigured={config?.gemini_configured} onClose={() => setKeyOpen(false)} onSave={saveKey} />
    </div>
  );
}
