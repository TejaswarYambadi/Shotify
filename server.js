require('dotenv').config();
const express = require('express');
const path = require('path');
const validator = require('validator');
const { pool, initDB } = require('./database');

const app = express();
const PORT = process.env.PORT || 3000;

app.use(express.json());
app.use(express.urlencoded({ extended: true }));
app.use(express.static('public'));

// Initialize database
initDB();

// Utility functions
const generateCode = () => {
  const chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';
  let result = '';
  for (let i = 0; i < 6; i++) {
    result += chars.charAt(Math.floor(Math.random() * chars.length));
  }
  return result;
};

const isValidCode = (code) => /^[A-Za-z0-9]{6,8}$/.test(code);

// Health check endpoint
const startTime = Date.now();
app.get('/healthz', (req, res) => {
  const uptime = Math.floor((Date.now() - startTime) / 1000);
  res.json({ 
    ok: true, 
    version: '1.0',
    uptime: `${uptime}s`,
    system: {
      platform: process.platform,
      nodeVersion: process.version,
      memory: Math.round(process.memoryUsage().heapUsed / 1024 / 1024) + 'MB'
    }
  });
});

// API Routes
app.post('/api/links', async (req, res) => {
  try {
    const { url, customCode } = req.body;
    
    if (!url || !validator.isURL(url)) {
      return res.status(400).json({ error: 'Invalid URL' });
    }

    let code = customCode;
    if (code) {
      if (!isValidCode(code)) {
        return res.status(400).json({ error: 'Custom code must be 6-8 alphanumeric characters' });
      }
      // Check if code exists
      const existing = await pool.query('SELECT id FROM links WHERE code = $1', [code]);
      if (existing.rows.length > 0) {
        return res.status(409).json({ error: 'Code already exists' });
      }
    } else {
      // Generate unique code
      do {
        code = generateCode();
        const existing = await pool.query('SELECT id FROM links WHERE code = $1', [code]);
        if (existing.rows.length === 0) break;
      } while (true);
    }

    const result = await pool.query(
      'INSERT INTO links (code, target_url) VALUES ($1, $2) RETURNING *',
      [code, url]
    );

    res.json(result.rows[0]);
  } catch (error) {
    console.error(error);
    res.status(500).json({ error: 'Server error' });
  }
});

app.get('/api/links', async (req, res) => {
  try {
    const result = await pool.query('SELECT * FROM links ORDER BY created_at DESC');
    res.json(result.rows);
  } catch (error) {
    console.error(error);
    res.status(500).json({ error: 'Server error' });
  }
});

app.get('/api/links/:code', async (req, res) => {
  try {
    const { code } = req.params;
    const result = await pool.query('SELECT * FROM links WHERE code = $1', [code]);
    
    if (result.rows.length === 0) {
      return res.status(404).json({ error: 'Link not found' });
    }

    res.json(result.rows[0]);
  } catch (error) {
    console.error(error);
    res.status(500).json({ error: 'Server error' });
  }
});

app.delete('/api/links/:code', async (req, res) => {
  try {
    const { code } = req.params;
    const result = await pool.query('DELETE FROM links WHERE code = $1 RETURNING *', [code]);
    
    if (result.rows.length === 0) {
      return res.status(404).json({ error: 'Link not found' });
    }

    res.json({ message: 'Link deleted successfully' });
  } catch (error) {
    console.error(error);
    res.status(500).json({ error: 'Server error' });
  }
});

// Web Routes
app.get('/', (req, res) => {
  res.sendFile(path.join(__dirname, 'public', 'index.html'));
});

app.get('/code/:code', (req, res) => {
  res.sendFile(path.join(__dirname, 'public', 'stats.html'));
});

app.get('/healthz', (req, res, next) => {
  if (req.headers.accept && req.headers.accept.includes('text/html')) {
    res.sendFile(path.join(__dirname, 'public', 'health.html'));
  } else {
    next();
  }
});

// Redirect route
app.get('/:code', async (req, res) => {
  try {
    const { code } = req.params;
    
    if (!isValidCode(code)) {
      return res.status(404).send('Not found');
    }

    const result = await pool.query('SELECT * FROM links WHERE code = $1', [code]);
    
    if (result.rows.length === 0) {
      return res.status(404).send('Not found');
    }

    const link = result.rows[0];
    
    // Update click count and last clicked time
    await pool.query(
      'UPDATE links SET total_clicks = total_clicks + 1, last_clicked = $1 WHERE code = $2',
      [new Date().toISOString(), code]
    );

    res.redirect(302, link.target_url);
  } catch (error) {
    console.error(error);
    res.status(500).send('Server error');
  }
});

app.listen(PORT, () => {
  console.log(`Server running on port ${PORT}`);
});