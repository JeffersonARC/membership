@echo off
REM Starts the JARC membership app locally with simulated PayPal.
cd /d "%~dp0"
set PAYPAL_ENV=mock
python -m flask --app app run --debug
