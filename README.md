# Shortifyy - URL Shortener

A simple and efficient URL shortener web application built with Node.js, Express, and PostgreSQL.

## Features

- ✅ Create short links with optional custom codes
- ✅ URL validation and duplicate code prevention
- ✅ Click tracking and statistics
- ✅ Link management (view, delete)
- ✅ Responsive design with clean UI
- ✅ Search and filter functionality
- ✅ Health check endpoint
- ✅ RESTful API

## Tech Stack

- **Backend**: Node.js, Express.js
- **Database**: PostgreSQL
- **Frontend**: Vanilla HTML, CSS, JavaScript
- **Deployment**: Ready for Vercel, Render, or Railway

## Quick Start

1. **Clone and install dependencies**
   ```bash
   npm install
   ```

2. **Set up environment variables**
   ```bash
   cp .env.example .env
   # Edit .env with your database URL
   ```

3. **Run the application**
   ```bash
   npm start
   # or for development
   npm run dev
   ```

4. **Visit** `http://localhost:3000`

## Environment Variables

Create a `.env` file with:

```
DATABASE_URL=postgresql://username:password@hostname:port/database
BASE_URL=http://localhost:3000
PORT=3000
```

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/healthz` | Health check |
| POST | `/api/links` | Create short link |
| GET | `/api/links` | List all links |
| GET | `/api/links/:code` | Get link stats |
| DELETE | `/api/links/:code` | Delete link |

## Routes

| Path | Description |
|------|-------------|
| `/` | Dashboard |
| `/code/:code` | Link statistics |
| `/:code` | Redirect to target URL |

## Database Schema

```sql
CREATE TABLE links (
  id SERIAL PRIMARY KEY,
  code VARCHAR(8) UNIQUE NOT NULL,
  target_url TEXT NOT NULL,
  total_clicks INTEGER DEFAULT 0,
  last_clicked TIMESTAMP,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

## Deployment

### Vercel + Neon PostgreSQL

1. Push to GitHub
2. Connect to Vercel
3. Set up Neon PostgreSQL database
4. Add `DATABASE_URL` environment variable
5. Deploy

### Render + PostgreSQL

1. Create new Web Service on Render
2. Connect GitHub repository
3. Add PostgreSQL database
4. Set environment variables
5. Deploy

## Features Implemented

- [x] URL shortening with custom codes
- [x] Click tracking and analytics
- [x] Link management (CRUD operations)
- [x] Responsive web interface
- [x] Search and filter functionality
- [x] Form validation and error handling
- [x] Health check endpoint
- [x] RESTful API design
- [x] Database integration
- [x] Copy to clipboard functionality

## Code Structure

```
├── server.js          # Main Express server
├── database.js        # Database connection and setup
├── package.json       # Dependencies and scripts
├── public/
│   ├── index.html     # Dashboard page
│   ├── stats.html     # Statistics page
│   └── style.css      # Styles
└── README.md          # Documentation
```

## License

MIT License