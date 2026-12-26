/**
 * The Help window (Spec 7, Help; boards HelpHome, HelpArticle): search and the contents on the
 * left, the page on the right. Pages link to each other and end with a button into the app and
 * their See also list. It is part of the app, so it works offline.
 */
import { ChevronDown, ChevronRight, CircleHelp, FolderOpen, Keyboard, Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type MutableRefObject } from "react";
import { Markdown } from "./markdown";
import { PAGES, TOPICS, pageById, type HelpPage } from "./pages";
import { searchHelp } from "./search";
import "./help.css";
import { BackToPhotos } from "../components/BackToPhotos";
import { ABOUT_ID, ABOUT_TITLE, About } from "./About";
import { CloseButton } from "../components/CloseButton";

interface Props {
  /** null: the start page. */
  page: string | null;
  onPage: (id: string | null) => void;
  onClose: () => void;
  /** Run a menu command (the page's button into the app). */
  onCommand: (command: string) => void;
  /** Set to what Enter in the search does: open the first result. */
  onEnter: MutableRefObject<() => void>;
  /** Show log folder (the desktop app opens it; a browser says where messages go). */
  onShowLogFolder?: () => void;
}

const START: { id: string; words: string }[] = [
  { id: "getting-started", words: "Your first import" },
  { id: "finding", words: "Finding photos" },
  { id: "settings", words: "Dark, light or match the system" },
];

export function HelpWindow({ page, onPage, onClose, onCommand, onEnter, onShowLogFolder }: Props) {
  const current = page ? pageById(page) : undefined;
  const [query, setQuery] = useState("");
  const [openTopics, setOpenTopics] = useState<Set<string>>(() => new Set([current ? current.topic : "Getting started"]));
  const hits = useMemo(() => searchHelp(query), [query]);
  const pageTop = useRef<HTMLElement>(null);

  const go = (id: string | null) => {
    if (id === ABOUT_ID) {
      setQuery("");
      onPage(ABOUT_ID);
      return;
    }
    const p = id ? pageById(id) : undefined;
    if (p) setOpenTopics((s) => new Set(s).add(p.topic));
    setQuery("");
    onPage(p ? p.id : null);
  };
  onEnter.current = () => {
    if (hits.length) go(hits[0].page.id);
  };

  useEffect(() => {
    pageTop.current?.scrollTo?.(0, 0);
  }, [page]);

  const toggle = (topic: string) =>
    setOpenTopics((s) => {
      const n = new Set(s);
      if (n.has(topic)) n.delete(topic);
      else n.add(topic);
      return n;
    });

  return (
    <div className="hp-window" role="dialog" aria-label="Help">
      <header className="hp-head">
        <BackToPhotos onBack={onClose} escHint />
        <strong className="hp-title">
          <CircleHelp size={16} aria-hidden /> Help
        </strong>
        <span className="muted small">works offline · F1 opens the page for the window you are in</span>
        <span className="spacer" />
        <button className="btn ghost hp-icon-btn head-btn" onClick={() => go("keys")}>
          <Keyboard size={20} aria-hidden /> Keyboard shortcuts
        </button>
        {onShowLogFolder && (
          <button className="btn ghost hp-icon-btn head-btn" onClick={onShowLogFolder}>
            <FolderOpen size={20} aria-hidden /> Show log folder
          </button>
        )}
        <CloseButton onClose={onClose} label="Close Help" />
      </header>
      <div className="hp-body">
        <nav className="hp-nav" aria-label="Help contents">
          <span className="hp-search">
          <Search size={14} aria-hidden className="hp-search-icon" />
          <input
            id="help-search"
            className="input"
            type="search"
            autoFocus
            aria-label="Search help"
            placeholder="Search help"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          </span>
          {query.trim() ? (
            <ul className="hp-results" aria-label="Search results">
              {!hits.length && <li className="muted small">Nothing in Help matches “{query.trim()}”.</li>}
              {hits.map(({ page: p, snippet }) => (
                <li key={p.id}>
                  <button className="hp-result" onClick={() => go(p.id)}>
                    <span className="muted small">{p.topic} ›</span> <strong>{p.title}</strong>
                    {snippet && <span className="muted small hp-snippet">{snippet}</span>}
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <>
            <button className={`hp-page-link hp-about-link${page === ABOUT_ID ? " on" : ""}`} aria-current={page === ABOUT_ID ? "page" : undefined} onClick={() => go(ABOUT_ID)}>
              {ABOUT_TITLE}
            </button>
            <ul className="hp-topics">
              {TOPICS.map((topic) => {
                const isOpen = openTopics.has(topic);
                return (
                  <li key={topic}>
                    <button className="hp-topic" aria-expanded={isOpen} onClick={() => toggle(topic)}>
                      <span className="hp-caret">{isOpen ? <ChevronDown size={13} aria-hidden /> : <ChevronRight size={13} aria-hidden />}</span> {topic}
                    </button>
                    {isOpen && (
                      <ul>
                        {PAGES.filter((p) => p.topic === topic).map((p) => (
                          <li key={p.id}>
                            <button className={`hp-page-link${p.id === current?.id ? " on" : ""}`} aria-current={p.id === current?.id ? "page" : undefined} onClick={() => go(p.id)}>
                              {p.title}
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </li>
                );
              })}
            </ul>
            </>
          )}
        </nav>
        <main className="hp-page" ref={pageTop}>
          {page === ABOUT_ID ? <About /> : current ? <Article page={current} go={go} onCommand={onCommand} /> : <Start go={go} />}
        </main>
      </div>
    </div>
  );
}

function Start({ go }: { go: (id: string) => void }) {
  return (
    <article className="hp-article">
      <h1>How can we help?</h1>
      <p className="muted">Search above, pick a topic, or start with one of these.</p>
      <div className="hp-cards">
        {START.map((s) => (
          <button key={s.id} className="hp-card" onClick={() => go(s.id)}>
            <strong>{s.words}</strong>
            <span className="link">Read →</span>
          </button>
        ))}
      </div>
      <p className="hp-box">
        <strong>Help in every window.</strong> The ? or F1 in any window opens the page about that window. Help is part of the app,
        so it works without the internet, and the same pages are in the web and phone apps.
      </p>
    </article>
  );
}

function Article({ page, go, onCommand }: { page: HelpPage; go: (id: string | null) => void; onCommand: (command: string) => void }) {
  return (
    <article className="hp-article" aria-label={page.title}>
      <div className="muted small">
        <button className="link" onClick={() => go(null)}>
          Help
        </button>{" "}
        › {page.topic}
      </div>
      <h1>{page.title}</h1>
      <Markdown text={page.text} onLink={go} />
      {page.opens && (
        <button className="btn primary hp-open" onClick={() => onCommand(page.opens!.command)}>
          {page.opens.label} →
        </button>
      )}
      {page.related.length > 0 && (
        <footer className="hp-see">
          <strong>See also</strong>
          {page.related.map((id) => {
            const p = pageById(id);
            return p ? (
              <button key={id} className="link" onClick={() => go(id)}>
                {p.title}
              </button>
            ) : null;
          })}
        </footer>
      )}
    </article>
  );
}
