// A small Node ESM service shaped like the apps Constellation is tested against. Not a real app.
import http from 'node:http'
import { createPool } from './lib/db.mjs'

const pool = createPool(process.env.DATABASE_URL)

http.createServer(async (req, res) => {
  const { rows } = await pool.query('SELECT 1 AS ok')
  res.end(JSON.stringify(rows[0]))
}).listen(7900, '0.0.0.0')
