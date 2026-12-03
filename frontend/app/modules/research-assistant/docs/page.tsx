'use client'

import { BookOpen, MessageSquare, Sparkles, UploadCloud } from 'lucide-react'
import { A, B, Bullets, C, DocsPage, Faq, Note, Section, Steps, Table, idx } from '@/components/docs/kit'

// Facts on this page come from the code; keep them in sync when limits change:
//   backend/app/routers/ingest.py      ALLOWED_FILE_EXTENSIONS, MAX_FILE_SIZE_BYTES
//   backend/app/rag/ingester.py        chunk size, YouTube and web page import
//   backend/app/rag/embedder.py        Gemini key needed for document search
//   backend/app/routers/chat.py        top_k for chat (5)
//   backend/app/routers/generate.py    DEFAULT_TOP_K for summaries, notes, flashcards, mind maps (20)
//   frontend/app/modules/research-assistant/page.tsx  quick actions

const TOC = [
  ['how', 'How it works'],
  ['sources', 'Add sources'],
  ['chat', 'Ask questions'],
  ['actions', 'Quick actions'],
  ['sessions', 'Conversations and history'],
  ['setup', 'What it needs'],
  ['limits', 'Limits'],
  ['trouble', 'Troubleshooting'],
] as const
const n = (id: (typeof TOC)[number][0]) => idx(TOC.findIndex(t => t[0] === id) + 1)

export default function ResearchAssistantDocsPage() {
  return (
    <DocsPage
      module="Research Assistant"
      moduleHref="/modules/research-assistant"
      title="Research Assistant"
      intro="Give it your PDFs, Word files, YouTube videos and web pages, then ask questions about them. Answers come from your sources, and it can turn them into summaries, notes, flashcards, quizzes and mind maps."
      cards={[
        { icon: UploadCloud, title: 'Add sources', body: 'Upload PDF, Word or text files, or paste a YouTube or web page link.', anchor: '#sources' },
        { icon: MessageSquare, title: 'Ask questions', body: 'Chat with your sources. Each answer is built from the passages that match your question.', anchor: '#chat' },
        { icon: Sparkles, title: 'Generate study material', body: 'One click for a summary, notes, flashcards, a quiz, citations or a mind map.', anchor: '#actions' },
        { icon: BookOpen, title: 'Keep your research', body: 'Every conversation is saved in your workspace, with its sources.', anchor: '#sessions' },
      ]}
      toc={TOC}
      ctaText={<>Ready to <span className="text-[var(--ws-accent-soft)]">start researching?</span></>}
      ctaLabel="Open Research Assistant"
    >
      <Section id="how" index={n('how')} title="How it works">
        <p>
          The Research Assistant doesn&apos;t answer from what the AI model happens to remember. It answers from the
          sources you give it:
        </p>
        <Steps>
          <li><B>Read</B>: the text is taken out of your file, the video&apos;s transcript or the web page.</li>
          <li><B>Split and index</B>: the text is cut into short passages (about 500 words each) and indexed so they can be found by meaning, not just by exact words.</li>
          <li><B>Find</B>: when you ask something, the passages closest to your question are picked out.</li>
          <li><B>Answer</B>: the model writes the answer from those passages and the conversation so far.</li>
        </Steps>
        <Note>
          Because answers are built from the passages that match best, a vague question can miss the part of a document you
          meant. If an answer looks off, ask again with the specific terms, names or section titles used in the source.
        </Note>
      </Section>

      <Section id="sources" index={n('sources')} title="Add sources">
        <p>Click the <B>+</B> button at the left of the message box. Under <B>Ingest sources</B> you can:</p>
        <Table
          head={['Source', 'How', 'Good to know']}
          rows={[
            ['Files', <span key="f">Choose <B>Upload files</B> and pick one or more files.</span>, 'PDF (.pdf), Word (.docx) and plain text (.txt), up to 50 MB each. Scanned PDFs without a text layer have no text to read.'],
            ['YouTube', <span key="y">Choose <B>YouTube URL</B>, paste the link, press Enter.</span>, 'Uses the video’s captions. Videos without captions can’t be added.'],
            ['Web page', <span key="w">Choose <B>Web page URL</B>, paste a link starting with <C>http://</C> or <C>https://</C>.</span>, 'Reads the page’s text. Pages behind a login, or that only show content after JavaScript runs, may come back empty.'],
          ]}
        />
        <p>
          Each file appears above the message box with a spinner while it&apos;s read, then a green check once it&apos;s
          indexed, or <B>error</B> if it failed: hover over it to see why. The header then shows how many passages and
          sources the conversation has. You can add more sources at any time, and later questions use all of them together.
        </p>
        <Note tone="warn">
          Older Word files (<C>.doc</C>), Markdown, CSV and images aren&apos;t supported yet. Save the file as PDF, .docx or
          .txt first.
        </Note>
      </Section>

      <Section id="chat" index={n('chat')} title="Ask questions">
        <Steps>
          <li>Add at least one source and wait for its green check.</li>
          <li>Type your question and press Enter.</li>
          <li>The answer appears as it is written. Click the stop button to cut it short.</li>
        </Steps>
        <p>Questions that work well:</p>
        <Bullets>
          <li>&ldquo;What does chapter 3 say about <i>X</i>?&rdquo;, which names the part you mean.</li>
          <li>&ldquo;Compare what the two papers say about <i>Y</i>.&rdquo;, which uses everything you added.</li>
          <li>&ldquo;Explain <i>Z</i> in simple terms, with an example from the text.&rdquo;</li>
        </Bullets>
        <p>
          You can also chat without adding any sources; the assistant then answers like a normal AI chat, and its answers
          aren&apos;t based on your documents.
        </p>
      </Section>

      <Section id="actions" index={n('actions')} title="Quick actions">
        <p>Open the <B>+</B> menu and pick one of the <B>Quick actions</B>. They work on everything you&apos;ve added to the conversation:</p>
        <Table
          head={['Action', 'What you get']}
          rows={[
            ['Summary', 'An overview of the main points.'],
            ['Notes', 'Structured study notes with the key concepts and details.'],
            ['Flashcards', 'Question-and-answer cards to study from, grouped by topic.'],
            ['Quiz', 'Five challenging questions on the key topics.'],
            ['Citations', 'The references and sources mentioned in your material, formatted as a list.'],
            ['Mindmap', 'A map of the main topics and how they connect.'],
            ['Deck Report', 'The main arguments, supporting evidence and key takeaways, ready to turn into slides.'],
          ]}
        />
        <Note>
          Quick actions read the 20 passages most relevant to the task, not every page. For a long book or many sources they
          cover the main themes, not every detail. For full coverage, run them on one chapter or document at a time, in
          separate conversations.
        </Note>
        <p>Quiz, Citations and Deck Report also work without sources: they then use the conversation so far.</p>
      </Section>

      <Section id="sessions" index={n('sessions')} title="Conversations and history">
        <Bullets>
          <li>Each conversation has its own sources. A new conversation starts empty, and sources added in one don&apos;t show up in another.</li>
          <li>Conversations are saved in the current workspace and listed under Research Assistant in the sidebar. In a team workspace, your teammates can open them too.</li>
          <li>Once a conversation has sources, a trash button appears at the top right (<B>Clear all ingested data</B>). It removes this conversation&apos;s sources and starts over.</li>
        </Bullets>
      </Section>

      <Section id="setup" index={n('setup')} title="What it needs">
        <Table
          head={['Need', 'Why', 'Who sets it up']}
          rows={[
            ['A Google Gemini key', 'Indexing and finding passages uses Gemini embeddings, whichever model writes the answers.', <span key="g">A workspace owner, in <A href="/modules/settings?tab=ai">Settings → AI models</A>, unless the server provides one.</span>],
            ['An AI model', 'Writes the answers and the study material.', <span key="m"><A href="/modules/settings?tab=ai">Settings → AI models</A>.</span>],
            ['Editor role', 'Adding sources, chatting and quick actions change the workspace.', <span key="r">A workspace owner, in <A href="/modules/settings?tab=members">Settings → Members</A>.</span>],
          ]}
        />
      </Section>

      <Section id="limits" index={n('limits')} title="Limits">
        <Table
          head={['What', 'Limit']}
          rows={[
            ['File types', 'PDF, Word (.docx) and plain text (.txt).'],
            ['File size', '50 MB per file.'],
            ['Chat answers', 'Built from the 5 passages that best match each question.'],
            ['Quick actions', 'Built from the 20 passages most relevant to the task.'],
            ['Blocked sites', 'Sites an owner has blocked in Settings → Parental controls can’t be added.'],
          ]}
        />
      </Section>

      <Section id="trouble" index={n('trouble')} title="Troubleshooting">
        <Faq items={[
          ['“Document search needs a Google Gemini key”', <span key="1">Indexing needs a Gemini key even if answers come from another model. A workspace owner can add one in <A href="/modules/settings?tab=ai">Settings → AI models</A>.</span>],
          ['“Unsupported file type”', 'Only .pdf, .docx and .txt files can be added. Convert the file first, or copy its text into a .txt file.'],
          ['“No text content found in the source”', 'The file or page had no readable text: usually a scanned PDF (pictures of pages), an empty page, or a page that needs a login. Use a PDF with selectable text, or paste the text into a .txt file.'],
          ['A YouTube video fails to add', 'The video has no captions, or they are turned off. Try another video, or add the transcript as a .txt file.'],
          ['“… is blocked in this workspace”', 'A workspace owner blocked that site in Settings → Parental controls.'],
          ['A file shows “error”', 'Hover over it to see the reason; the most common ones are listed above.'],
          ['The answer ignores my document', 'Check that the file has a green check. Then ask with the exact words the document uses: answers only see the passages that match your question.'],
          ['“Could not connect to the backend”', 'The server isn’t reachable. Refresh the page; if it keeps happening, ask whoever runs ProdSuite to check the backend.'],
        ]} />
      </Section>
    </DocsPage>
  )
}
