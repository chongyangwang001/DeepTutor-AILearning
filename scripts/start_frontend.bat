@echo off
REM ailearning Frontend Startup Script
REM Starts the frontend Next.js development server

REM Move to the project root (this script lives in scripts/)
cd /d "%~dp0.."
echo Starting ailearning Frontend...
echo The actual frontend URL will be printed after the port check.
echo Press Ctrl+C to stop the server.
cd web
npm run dev -- -p 3782
pause
