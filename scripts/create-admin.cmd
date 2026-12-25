@echo off
setlocal
cd /d "%~dp0.."
echo GPU Radar - create a local Django administrator
echo Enter your own username and password. Password input is hidden.
docker compose exec web python manage.py createsuperuser
if errorlevel 1 (
    echo Account creation did not complete.
) else (
    echo Open http://127.0.0.1:8077/admin/assistant/
)
pause
