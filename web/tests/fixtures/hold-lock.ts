/**
 * Another program writing: a separate process that holds the database's write lock for `ms`, the way a
 * run does. A separate process, because node:sqlite waits synchronously. Resolves once the lock is held;
 * `released` resolves when it's let go.
 */
import { spawn } from "node:child_process"

const HOLD = `
const { DatabaseSync } = require("node:sqlite")
const conn = new DatabaseSync(process.argv[1], { timeout: 5000 })
conn.exec("BEGIN IMMEDIATE")
process.stdout.write("held")
setTimeout(() => { conn.exec("ROLLBACK"); conn.close() }, Number(process.argv[2]))
`

export async function holdLock(file: string, ms: number): Promise<{ released: Promise<void> }> {
  const child = spawn(process.execPath, ["--no-warnings", "-e", HOLD, file, String(ms)], { stdio: ["ignore", "pipe", "inherit"] })
  const released = new Promise<void>((resolve, reject) => child.once("exit", (code) => (code === 0 ? resolve() : reject(new Error(`the lock holder exited ${code}`)))))
  await Promise.race([new Promise<void>((resolve) => child.stdout.once("data", () => resolve())), released])
  return { released }
}
