# Repository Guidelines

## Project Structure & Module Organization

The project layout has yet to be established. When adding the first component, document where its source code, tests, and assets live. Follow the language or framework's standard layout so contributors can find the entry point, test suite, and configuration. Use `rg --files` from the repository root to inspect the available files.

## Build, Test, and Development Commands

Build, test, and local run commands have yet to be configured. When introducing tooling, add the prerequisites and exact commands to the README. Include the directory to run each command from and any required environment variables. Once Git is initialized, run `git diff --check` to catch whitespace errors in unstaged changes and `git diff --cached --check` for staged changes.

## Coding Style & Naming Conventions

Follow the selected language's standard indentation and naming conventions until the project establishes its own. Use descriptive file and symbol names. When adding a formatter or linter, commit its configuration and document the command contributors should run.

## Testing Guidelines

Choose a test framework when adding the first testable behavior. Follow its naming and discovery conventions, and document commands for running the full suite and a single test. For bug fixes, add a regression test when practical. Record any coverage threshold here once the project adopts one.

## Commit & Pull Request Guidelines

Use short, imperative commit subjects such as `Add configuration validation`. In pull requests, summarize what changed and why, list the verification you ran, and link related issues when available. Include screenshots for visible interface changes.
