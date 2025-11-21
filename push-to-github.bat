@echo off
echo Initializing git repository...
git init

echo Adding all files...
git add .

echo Creating initial commit...
git commit -m "Initial commit: Shortifyy URL shortener with Node.js, Express, and PostgreSQL"

echo Adding remote repository...
git remote add origin https://github.com/TejaswarYambadi/Shotify.git

echo Pushing to GitHub...
git push -u origin main

echo Done! Code pushed to GitHub.
pause