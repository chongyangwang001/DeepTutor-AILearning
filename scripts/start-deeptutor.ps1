# Compatibility entry point for existing deployment commands.
& (Join-Path $PSScriptRoot 'start-ailearning.ps1') @args
