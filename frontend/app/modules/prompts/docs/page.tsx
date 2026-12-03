'use client'

import { Braces, Gauge, SplitSquareHorizontal, Workflow } from 'lucide-react'
import { A, B, Bullets, C, CopyBlock, DocsPage, Faq, H, Note, Section, Steps, Table, idx } from '@/components/docs/kit'

// Facts on this page come from the code; keep them in sync when limits change:
//   backend/app/prompt_playground/utils/variable_parser.py   {{variable}} syntax
//   backend/app/prompt_playground/schemas/execution_schema.py parameter ranges
//   backend/app/prompt_playground/utils/pricing.py            cost estimates
//   frontend/app/modules/prompts/page.tsx                     buttons, tabs, shortcuts
//   frontend/components/prompts/versions-panel.tsx            Versions tab, live version
//   backend/app/workflow_engine/blocks/library.py             the workflow "Library prompt" step

const TOC = [
  ['what', 'What it’s for'],
  ['first', 'Write and test a prompt'],
  ['variables', 'Variables'],
  ['compare', 'Compare two models'],
  ['params', 'Parameters'],
  ['schema', 'Structured output'],
  ['library', 'Versions and the library'],
  ['workflows', 'Use a prompt in workflows'],
  ['metrics', 'Speed, tokens and cost'],
  ['trouble', 'Troubleshooting'],
] as const
const n = (id: (typeof TOC)[number][0]) => idx(TOC.findIndex(t => t[0] === id) + 1)

export default function PromptsDocsPage() {
  return (
    <DocsPage
      module="Prompt Library"
      moduleHref="/modules/prompts"
      title="Prompt Library"
      intro="Write a prompt once, test it on real models, compare them side by side, and keep every version in your workspace for the whole team."
      cards={[
        { icon: Braces, title: 'Reusable prompts', body: 'Mark the parts that change as {{variables}} and fill them in for each test.', anchor: '#variables' },
        { icon: SplitSquareHorizontal, title: 'Compare models', body: 'Run the same prompt on two models at once and see which answers better.', anchor: '#compare' },
        { icon: Gauge, title: 'Measure', body: 'Every run shows how long it took, the tokens used and an estimated cost.', anchor: '#metrics' },
        { icon: Workflow, title: 'Power your workflows', body: 'Workflow steps run your saved prompts, so improving a prompt here improves every workflow using it.', anchor: '#workflows' },
      ]}
      toc={TOC}
      ctaText={<>Ready to <span className="text-[var(--ws-accent-soft)]">write a prompt?</span></>}
      ctaLabel="Open Prompt Library"
    >
      <Section id="what" index={n('what')} title="What it’s for">
        <p>
          A prompt is the instruction you give an AI model. Small wording changes can make a big difference, so it pays to
          test a prompt before you use it in a workflow, a script or a product. The Prompt Library is the place to do that:
        </p>
        <Bullets>
          <li>Try a prompt on different models and settings until the answers are right.</li>
          <li>Save the good ones so your team can find and reuse them.</li>
          <li>Keep the history of each prompt as it improves.</li>
          <li>Run them inside <A href="#workflows">workflows</A>, and control which version every workflow uses.</li>
        </Bullets>
      </Section>

      <Section id="first" index={n('first')} title="Write and test a prompt">
        <Steps>
          <li>Open <A href="/modules/prompts">Prompt Library</A> and press <B>+</B> (or ⌘N / Ctrl N) for a new prompt. Give it a name.</li>
          <li>Optionally write a <B>System prompt</B>: who the model should be and how it should answer (&ldquo;You are a concise technical editor…&rdquo;).</li>
          <li>Write the <B>User prompt</B>: the actual task.</li>
          <li>Pick a model at the top of the output panel.</li>
          <li>Click <B>Run</B> (⌘↵ / Ctrl Enter). The answer streams into the output panel.</li>
          <li>When you like it, click <B>Save to library</B> (⌘S / Ctrl S). It becomes version 1.</li>
        </Steps>
        <Note>
          The models you can pick come from your workspace&apos;s settings. If the list is empty or a provider is missing, a
          workspace owner can add a key in <A href="/modules/settings?tab=ai">Settings → AI models</A>.
        </Note>
      </Section>

      <Section id="variables" index={n('variables')} title="Variables">
        <p>
          Put the parts that change between uses in double braces. Names may contain letters, digits and <C>_</C>:
        </p>
        <CopyBlock language="prompt" code={`Summarize the following {{document_type}} for a {{audience}}.
Keep it under {{word_limit}} words.

{{text}}`} />
        <p>
          A <B>Variables</B> box appears below the prompt with one field per variable (&ldquo;4 variable(s) detected&rdquo;). Fill
          them in and run; the values are put into the prompt before it&apos;s sent. The saved prompt keeps the{' '}
          <C>{'{{placeholders}}'}</C>, so it can be reused with other values.
        </p>
      </Section>

      <Section id="compare" index={n('compare')} title="Compare two models">
        <p>
          Switch from <B>Single Run</B> to <B>Compare</B> at the top. The output area splits into <B>A</B> and <B>B</B>; pick a
          model for each and click <B>Run</B>. Both get the same prompt, variables and parameters, and each shows its own
          speed, tokens and cost. Use it to check whether a cheaper or faster model is good enough for the task.
        </p>
      </Section>

      <Section id="params" index={n('params')} title="Parameters">
        <p>The <B>Params</B> tab on the right changes how the model answers:</p>
        <Table
          head={['Parameter', 'Range', 'Default', 'What it does']}
          rows={[
            ['Temperature', '0 – 2', '0.7', 'How varied the answers are. Low (0–0.3) gives consistent, focused answers, good for extraction and facts. High (1+) gives more creative, varied ones.'],
            ['Max Tokens', '256 – 8,192', '2,048', 'The longest answer allowed, in tokens (roughly ¾ of a word each). The answer is cut off when it’s reached.'],
            ['Top P', '0 – 1', '1.0', 'Another way to limit variety. Usually leave it at 1 and adjust Temperature instead.'],
          ]}
        />
      </Section>

      <Section id="schema" index={n('schema')} title="Structured output">
        <p>
          When the answer will be read by code, you want JSON in a fixed shape, not prose. In the <B>Schema</B> tab, turn on{' '}
          <B>Enable JSON Schema</B> and describe the structure you expect:
        </p>
        <CopyBlock language="json" code={`{
  "type": "object",
  "properties": {
    "sentiment": { "type": "string", "enum": ["positive", "neutral", "negative"] },
    "summary":   { "type": "string" }
  },
  "required": ["sentiment", "summary"]
}`} />
        <p>The model is asked to answer in that shape. Check the output before relying on it in production, especially with smaller models.</p>
      </Section>

      <Section id="library" index={n('library')} title="Versions and the library">
        <Bullets>
          <li>The first save adds the prompt to the library as v1 (<B>Save to library</B>). After that the button reads <B>Save as new version</B>, and each save adds v2, v3… The latest number and the live version show next to the name.</li>
          <li>The <B>Versions</B> tab lists every version. <B>Changes</B> shows what differs from the text in the editor, <B>Restore</B> puts an old version back in the editor (save it to keep it as a new version), and <B>Make live</B> chooses the version workflows use.</li>
          <li><B>Clone</B> makes a copy to experiment with, leaving the original alone.</li>
          <li>Use the search box above the list to find a prompt, and the heart to mark favorites.</li>
          <li>Deleting a prompt removes it with all its versions; you&apos;re asked to confirm first.</li>
          <li>The <B>History</B> tab lists earlier runs with their model, output and metrics. Click one to load it back into the output panel.</li>
        </Bullets>
        <p>
          Prompts belong to the current workspace, so everyone in a team workspace sees the same library. Viewers can browse
          prompts and history; running and saving needs the Editor role (<A href="/modules/settings?tab=members">Settings → Members</A>).
        </p>
      </Section>

      <Section id="workflows" index={n('workflows')} title="Use a prompt in workflows">
        <p>
          A saved prompt can run as a step in a workflow, with its variables filled from the workflow&apos;s data. Tune the
          prompt here, and the workflows using it get the better version.
        </p>
        <Steps>
          <li>Save the prompt in the library.</li>
          <li>In <A href="/modules/workflow-automation">Workflows</A>, add a <B>Library prompt</B> step and choose the prompt.</li>
          <li>Pick a version: <B>Live</B> follows the library, or <B>Always vN</B> pins one version.</li>
          <li>Fill each variable with a fixed value or a reference such as <C>{'{{trigger.text}}'}</C>.</li>
          <li>Later steps read the answer as <C>{'{{steps.<id>.output.text}}'}</C> (or its fields, if you chose JSON output).</li>
        </Steps>
        <H>Live and pinned versions</H>
        <Table
          head={['Step set to', 'Runs', 'Use it when']}
          rows={[
            ['Live', 'The prompt’s live version at the moment the step runs.', 'You want improvements in the library to reach the workflow without editing it.'],
            ['Always vN', 'That version, forever.', 'The workflow must not change until someone checks it, e.g. it sends emails or calls another system.'],
          ]}
        />
        <p>
          By default the live version is the latest one, so saving a new version puts it live straight away. To test changes
          before workflows pick them up, click <B>Make live</B> on the current version: it stays live while you save new
          versions, until you make another one live. The Versions tab&apos;s <B>Used by</B> list shows which workflows use the
          prompt and which version each follows, so you know what a change affects.
        </p>
        <Note>
          Workflow steps run on the workspace&apos;s workflow model from <A href="/modules/settings?tab=ai">Settings → AI models</A>,
          not the model you picked while testing here, and without the Params and Schema settings. Test with that model
          to see what the workflow will get.
        </Note>
      </Section>

      <Section id="metrics" index={n('metrics')} title="Speed, tokens and cost">
        <Table
          head={['Metric', 'Meaning']}
          rows={[
            ['Latency', 'How long the model took to answer, in seconds.'],
            ['Input tokens', 'The size of what was sent: system prompt, user prompt and variables.'],
            ['Output tokens', 'The size of the answer.'],
            ['Cost', 'An estimate from published per-token prices. Models without a known price use a generic rate, so treat it as a rough guide; your provider’s bill is the real number.'],
          ]}
        />
        <p>Workspace-wide AI usage is in <A href="/modules/settings?tab=usage">Settings → Usage</A>.</p>
      </Section>

      <Section id="trouble" index={n('trouble')} title="Troubleshooting">
        <Faq items={[
          ['There are no models to pick', <span key="1">The workspace has no AI model set up. A workspace owner can add a key in <A href="/modules/settings?tab=ai">Settings → AI models</A>.</span>],
          ['“That API key was removed or can’t be read any more”', 'The key behind the selected model was deleted. Pick another model, or add the key again in Settings → AI models.'],
          ['A variable was sent as {{name}}, or has no field', 'Fill in every variable field before running; a field you never typed in leaves the placeholder as it is. If a variable has no field at all, its name has a character other than letters, digits and _ (spaces and dashes aren’t allowed).'],
          ['The answer stops mid-sentence', 'It hit Max Tokens. Raise it in the Params tab.'],
          ['Answers change every time', 'Lower the Temperature, towards 0, for more consistent answers.'],
          ['A workflow step says “Fill in the prompt’s variables”', 'The version the step runs has a variable the step doesn’t fill. Open the step and fill every variable; a new version may have added one.'],
          ['A workflow step says the prompt “was deleted”', 'The prompt was removed from the library. Choose another prompt in the step.'],
        ]} />
      </Section>
    </DocsPage>
  )
}
