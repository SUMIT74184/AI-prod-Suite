'use client'

import { Blocks, Play, Rocket, Zap } from 'lucide-react'
import { A, B, Bullets, C, CopyBlock, DocsPage, Faq, H, Note, Section, Steps, Table, idx } from '@/components/docs/kit'

// Facts on this page come from the code; keep them in sync when blocks or limits change:
//   backend/app/workflow_engine/blocks/*.py   block names, fields and limits (library.py: Library prompt)
//   backend/app/workflow_engine/templating.py {{reference}} syntax
//   backend/app/workflow_engine/ops.py        condition operators
//   backend/app/workflow_engine/cron.py       MIN_INTERVAL_S for schedules
//   backend/app/workflow_engine/store.py      table limits
//   backend/app/routers/workflows.py          files, webhooks, draft vs published runs

const TOC = [
  ['concepts', 'Key ideas'],
  ['first', 'Build your first workflow'],
  ['triggers', 'Triggers: what starts a run'],
  ['steps', 'Steps you can add'],
  ['references', 'Pass data between steps'],
  ['runs', 'Run, watch and fix'],
  ['publish', 'Draft and published versions'],
  ['data', 'Secrets and tables'],
  ['roles', 'Who can do what'],
  ['limits', 'Limits'],
  ['trouble', 'Troubleshooting'],
] as const
const n = (id: (typeof TOC)[number][0]) => idx(TOC.findIndex(t => t[0] === id) + 1)

export default function WorkflowDocsPage() {
  return (
    <DocsPage
      module="Workflows"
      moduleHref="/modules/workflow-automation"
      title="Workflows"
      intro="Chain AI steps, checks, API calls and emails into a pipeline that runs on the server. Start it by hand, from an uploaded document, from another app, or on a schedule."
      cards={[
        { icon: Zap, title: 'Triggers', body: 'Run manually, on a document upload, from a webhook, or on a timetable.', anchor: '#triggers' },
        { icon: Blocks, title: 'Steps', body: 'AI, conditions, data transforms, HTTP calls, email, tables and PDF output.', anchor: '#steps' },
        { icon: Play, title: 'Watch every run', body: 'See each step’s input and output live, then retry or re-run from any step.', anchor: '#runs' },
        { icon: Rocket, title: 'Publish safely', body: 'Edit a draft freely; schedules and webhooks only run the version you publish.', anchor: '#publish' },
      ]}
      toc={TOC}
      ctaText={<>Ready to <span className="text-[var(--ws-accent-soft)]">automate something?</span></>}
      ctaLabel="Open Workflows"
    >
      <Section id="concepts" index={n('concepts')} title="Key ideas">
        <Table
          head={['Term', 'Meaning']}
          rows={[
            ['Workflow', 'A diagram of steps joined by connections. It belongs to the current workspace.'],
            ['Trigger', 'The first step: what starts a run. Every workflow has exactly one.'],
            ['Step', 'One block that does something: asks the AI, checks a value, calls an API…'],
            ['Run', 'One execution of the workflow, from trigger to the last step. Runs happen on the server, so you can close the page.'],
            ['Draft', 'The version you are editing. Saving changes only the draft.'],
            ['Published version', 'A frozen copy (v1, v2…) made with Publish. Webhooks and schedules always run this one.'],
          ]}
        />
      </Section>

      <Section id="first" index={n('first')} title="Build your first workflow">
        <p>The quickest way in is the example: in the workflow list, choose <B>+ New from the resume example</B> to get a complete workflow you can run and take apart. To build one from scratch:</p>
        <Steps>
          <li>Open <A href="/modules/workflow-automation">Workflows</A> and click <B>+ New workflow</B>. Give it a name at the top.</li>
          <li>Click <B>Choose a trigger</B>. Start with <B>Run manually</B>; it asks for a piece of text when you run it.</li>
          <li>Click <B>Add an action</B> and pick <B>AI step</B>. Choose the task <B>Summarize</B>; its input is already <C>{'{{trigger.text}}'}</C>, the text you&apos;ll type.</li>
          <li>Add a <B>Show result</B> step after it and set its value to the AI step&apos;s output with <B>Insert a reference…</B></li>
          <li>Press <B>Save</B> (Ctrl S), then <B>Run once</B>. Type some text and watch each step light up as it finishes.</li>
        </Steps>
        <H>Editing the diagram</H>
        <Bullets>
          <li>Click a step to open its settings on the right.</li>
          <li>Click <B>+</B> on a connection to insert a step there.</li>
          <li>Drag from one step&apos;s handle to another&apos;s to connect them.</li>
          <li>Select a step or connection and press Backspace (⌫) to remove it.</li>
          <li>The <B>Problems</B> list in the side panel shows anything that would stop the workflow from running, such as a missing field or an unknown reference.</li>
        </Bullets>
      </Section>

      <Section id="triggers" index={n('triggers')} title="Triggers: what starts a run">
        <Table
          head={['Trigger', 'Starts when', 'Gives the next steps']}
          rows={[
            ['Run manually', <span key="m">You click <B>Run once</B>. You choose the form fields it asks for (text, long text, number, yes/no; up to 20).</span>, <span key="m2">Each field by name, e.g. <C>{'{{trigger.text}}'}</C>.</span>],
            ['Upload a document', 'You upload a file when you run it. By default PDF, Word and text; Markdown, CSV and JSON can be turned on.', <span key="u2">The file&apos;s text as <C>{'{{trigger.text}}'}</C>, plus its name, type and size.</span>],
            ['Webhook', 'Another app sends an HTTP POST to the workflow’s secret URL.', <span key="w2">The request body as <C>{'{{trigger.body}}'}</C> and its query string as <C>{'{{trigger.query}}'}</C>.</span>],
            ['Schedule', <span key="s">On a timetable written as a cron expression in your time zone, e.g. <C>0 9 * * mon-fri</C> = 9:00 on weekdays. At most every 5 minutes.</span>, <span key="s2">The time it was due, as <C>{'{{trigger.scheduled_for}}'}</C>.</span>],
          ]}
        />
        <H>Webhooks</H>
        <p>
          Save the workflow, select the trigger and click <B>Create URL</B>. <B>Copy it right away</B>: it&apos;s shown only
          once, and anyone who has it can start the workflow. If it leaks, click <B>New URL</B> (the old one stops working) or{' '}
          <B>Turn off</B>. For extra safety, set a signing secret; callers must then sign each body:
        </p>
        <CopyBlock code={`curl -X POST "$WEBHOOK_URL" \\
  -H "Content-Type: application/json" \\
  -H "X-Signature-256: sha256=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac "$SIGNING_SECRET" | cut -d' ' -f2)" \\
  -d "$BODY"`} />
        <Note tone="warn">Webhooks and schedules only run the <a href="#publish" className="underline">published version</a>. Until you publish, a schedule shows &ldquo;Not running&rdquo; and the webhook answers &ldquo;This workflow isn&apos;t published.&rdquo;</Note>
      </Section>

      <Section id="steps" index={n('steps')} title="Steps you can add">
        <Table
          head={['Step', 'What it does']}
          rows={[
            ['AI step', 'Asks the AI model to extract, analyse or write. Pick a ready-made task (Summarize, Analyze text, Extract skills, Generate content…) or leave the task empty and write the whole prompt. Output is text, or JSON for tasks that return fields.'],
            ['Library prompt', <span key="l">Runs a saved prompt from the <A href="/modules/prompts">Prompt Library</A>, filling its variables from the workflow. Follow the prompt&apos;s live version or pin one; see <A href="/modules/prompts/docs#workflows">Use a prompt in workflows</A>.</span>],
            ['Condition', <span key="c">Checks a value and takes the <B>Yes</B> or the <B>No</B> branch. Checks: equals, not equals, contains, does not contain, greater than, less than, at least, at most, is empty, is not empty, is true, is false.</span>],
            ['Transform data', 'Builds a new object from earlier results, or filters a list.'],
            ['Validate input', 'Stops the run if data breaks rules you write as JSON Schema (required fields, types, lengths).'],
            ['HTTP request', <span key="h">Calls an API or posts to another service&apos;s webhook (GET, POST, PUT, PATCH, DELETE). Put tokens in headers as <C>{'{{secrets.NAME}}'}</C>.</span>],
            ['Send email', 'Sends the result to up to 10 addresses. Needs email set up on the server; otherwise the block shows as unavailable.'],
            ['Save to table', 'Stores a row in a workspace table. Saving again with the same key replaces that row.'],
            ['Read from table', 'Reads rows back from a workspace table.'],
            ['Show result', 'Shows a value as the run’s result, as Markdown, text or JSON.'],
            ['Export PDF', 'Turns Markdown or text into a PDF you can download from the run.'],
          ]}
        />
        <p>
          Every step also has <B>Retries, timeout and errors</B>: how many times to try (1–5), how long to wait before giving
          up, and whether an error should <B>fail</B> the run or <B>continue</B> to the next steps.
        </p>
      </Section>

      <Section id="references" index={n('references')} title="Pass data between steps">
        <p>
          Fields marked as templates accept references in double braces. Use <B>Insert a reference…</B> under a field to pick
          one instead of typing it:
        </p>
        <Table
          head={['Reference', 'Means']}
          rows={[
            [<C key="1">{'{{trigger.text}}'}</C>, 'A value from the trigger (a form field, the uploaded file’s text, the webhook body…).'],
            [<C key="2">{'{{steps.summary.output.text}}'}</C>, <span key="2b">The output of the step with id <C>summary</C>. JSON outputs go deeper: <C>{'{{steps.extract.output.skills}}'}</C>.</span>],
            [<C key="3">{'{{steps.extract.output.skills.0}}'}</C>, 'An item of a list, by position (starting at 0).'],
            [<C key="4">{'{{run.id}}'}</C>, 'Details of the run: id, workflow_id, version, started_at.'],
            [<C key="5">{'{{secrets.API_TOKEN}}'}</C>, 'A workspace secret. Only allowed in HTTP request URLs, headers and bodies; never sent to the AI or shown in run logs.'],
          ]}
        />
        <p>
          A field that is exactly one reference keeps the value&apos;s type (a list stays a list). A reference inside longer
          text is turned into text.
        </p>
      </Section>

      <Section id="runs" index={n('runs')} title="Run, watch and fix">
        <Bullets>
          <li><B>Run once</B> runs the draft. Once you&apos;ve published, a small selector next to it lets you run the draft or the published version.</li>
          <li>While it runs, each step shows its status. Click a step to see its <B>Input</B> and output.</li>
          <li><B>Stop</B> cancels the run. <B>Retry</B> starts a failed or cancelled run again, reusing the steps that already succeeded.</li>
          <li><B>Run from this step</B> re-runs from the selected step, reusing earlier steps&apos; results from the last run. Handy when only a late step needs fixing, so you don&apos;t pay for the AI steps again.</li>
          <li><B>Recent runs</B> lists earlier runs with their status; open one to see what each step did.</li>
        </Bullets>
        <p>&ldquo;Waiting for a worker…&rdquo; means the run is queued and will start as soon as the server has a free slot.</p>
      </Section>

      <Section id="publish" index={n('publish')} title="Draft and published versions">
        <p>
          <B>Publish</B> freezes the current draft as a new version (v1, v2…). You can keep editing the draft afterwards
          without affecting the published version. Webhooks and schedules pick up the new version as soon as you publish
          again.
        </p>
        <p>
          <B>Archive</B> hides a workflow and turns off its triggers. If a block it uses is switched off or a secret it needs is
          deleted after publishing, runs of that version are refused: fix the draft and publish a new version.
        </p>
      </Section>

      <Section id="data" index={n('data')} title="Secrets and tables">
        <p>Open <B>Secrets &amp; tables</B> at the top of the editor.</p>
        <H>Secrets</H>
        <p>
          Store API tokens and passwords here once, then use them as <C>{'{{secrets.NAME}}'}</C> in HTTP request steps.
          Names use capital letters, digits and <C>_</C> (for example <C>CRM_TOKEN</C>). Values are encrypted and never shown
          again after you save them; they are hidden in run logs.
        </p>
        <H>Tables</H>
        <p>
          Tables are created the first time a <B>Save to table</B> step writes to them. Names use lower-case letters, digits
          and <C>_</C>. In the dialog you can browse rows and delete rows or whole tables. Tables are shared by every workflow
          in the workspace.
        </p>
      </Section>

      <Section id="roles" index={n('roles')} title="Who can do what">
        <Table
          head={['Role', 'Can do']}
          rows={[
            ['Viewer, Reviewer', 'Open workflows read-only, see runs, their steps and outputs.'],
            ['Editor, Owner', 'Everything above, plus create, edit, publish, run, cancel and archive workflows, and manage secrets, tables and webhooks.'],
          ]}
        />
        <p>Invite people and change roles in <A href="/modules/settings?tab=members">Settings → Members</A>. AI steps use the workspace&apos;s model from <A href="/modules/settings?tab=ai">Settings → AI models</A>.</p>
      </Section>

      <Section id="limits" index={n('limits')} title="Limits">
        <Table
          head={['What', 'Limit']}
          rows={[
            ['Uploaded files', '20 MB each.'],
            ['Schedules', 'At most once every 5 minutes.'],
            ['Webhook calls', 'Body up to 256 KB; about 60 calls a minute per webhook.'],
            ['HTTP request step', 'Only public http/https addresses (not localhost or private networks); up to 60 s timeout; response up to 1 MB; 3 redirects.'],
            ['Email', 'Up to 10 recipients per step.'],
            ['Tables', '50 tables and 10,000 rows per workspace; 64 KB per row.'],
            ['Parallel steps', 'Up to 4 steps of a run at once.'],
          ]}
        />
      </Section>

      <Section id="trouble" index={n('trouble')} title="Troubleshooting">
        <Faq items={[
          ['“This workflow isn’t published yet. Publish it, or run the draft.”', 'You chose to run the published version but there isn’t one. Click Publish, or run the draft.'],
          ['My schedule never runs', 'Schedules only run the published version. Publish, then check the trigger panel says it’s running and not “paused”. Times use the time zone set on the trigger (UTC by default).'],
          ['The webhook answers 401', 'The workflow has a signing secret and the X-Signature-256 header doesn’t match the body. Sign the exact bytes you send.'],
          ['The webhook answers 429', 'Too many calls in a minute. Wait a minute and slow down the caller.'],
          ['“Email isn’t set up on this server”', <span key="e">Whoever runs ProdSuite needs to add <C>SMTP_HOST</C> and <C>SMTP_FROM</C> to <C>backend/.env</C>.</span>],
          ['“… points to a private or reserved address”', 'HTTP request steps can’t call localhost or private network addresses, for safety. Use a public URL.'],
          ['A reference shows as unknown', 'The step id is misspelled, or the step isn’t connected before this one. Use Insert a reference… to pick from the steps in reach.'],
          ['The run is stuck on “Waiting for a worker…”', 'All worker slots are busy or the server’s worker isn’t running. Wait a moment; if it doesn’t start, ask whoever runs ProdSuite.'],
        ]} />
      </Section>
    </DocsPage>
  )
}
