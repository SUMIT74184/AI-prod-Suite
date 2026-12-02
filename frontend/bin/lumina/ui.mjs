// Small terminal helpers: a spinner, questions, hidden input, opening a browser.

import { spawn } from 'node:child_process'
import * as readline from 'node:readline'
import chalk from 'chalk'

const FRAMES = ['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏']

/** A spinner on stderr (so piped output stays clean); silent when stderr isn't a terminal. */
export function spinner(quiet = false) {
  const tty = process.stderr.isTTY && !quiet
  let text = ''
  let i = 0
  let timer = null
  const draw = () => process.stderr.write(`\r\x1b[2K${chalk.cyan(FRAMES[i++ % FRAMES.length])} ${text}`)
  return {
    update(t) {
      text = t
      if (!tty) return
      if (!timer) timer = setInterval(draw, 80)
      draw()
    },
    stop(final) {
      if (timer) clearInterval(timer)
      timer = null
      if (tty) process.stderr.write('\r\x1b[2K')
      if (final && !quiet) process.stderr.write(final + '\n')
    },
  }
}

export function ask(question) {
  const rl = readline.createInterface({ input: process.stdin, output: process.stderr })
  return new Promise(resolve => rl.question(question, a => { rl.close(); resolve(a.trim()) }))
}

/** One-letter choice; Enter picks the default. */
export async function choose(question, letters = 'ynaq', def = 'n') {
  if (!process.stdin.isTTY) return def
  const a = (await ask(question)).toLowerCase().slice(0, 1) || def
  return letters.includes(a) ? a : def
}

/** Read a secret without echoing it. */
export function askHidden(question) {
  if (!process.stdin.isTTY) return readStdin()
  return new Promise(resolve => {
    process.stderr.write(question)
    const stdin = process.stdin
    stdin.setRawMode(true)
    stdin.resume()
    stdin.setEncoding('utf8')
    let value = ''
    const onData = ch => {
      for (const c of ch) {
        if (c === '\r' || c === '\n' || c === '\u0004') {
          stdin.setRawMode(false)
          stdin.pause()
          stdin.off('data', onData)
          process.stderr.write('\n')
          resolve(value.trim())
          return
        }
        if (c === '\u0003') { process.stderr.write('\n'); process.exit(130) }
        if (c === '\u007f' || c === '\b') { value = value.slice(0, -1); continue }
        value += c
      }
    }
    stdin.on('data', onData)
  })
}

export async function readStdin() {
  let data = ''
  for await (const chunk of process.stdin) data += chunk
  return data.trim()
}

export function openBrowser(url) {
  const cmd = process.platform === 'darwin' ? 'open' : process.platform === 'win32' ? 'cmd' : 'xdg-open'
  const args = process.platform === 'win32' ? ['/c', 'start', '', url] : [url]
  try {
    const child = spawn(cmd, args, { stdio: 'ignore', detached: true })
    child.on('error', () => {})
    child.unref()
    return true
  } catch {
    return false
  }
}

export const ok = t => `${chalk.green('✓')} ${t}`
export const bad = t => `${chalk.red('✗')} ${t}`
export const warn = t => `${chalk.yellow('!')} ${t}`
