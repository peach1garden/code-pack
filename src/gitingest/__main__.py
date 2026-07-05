"""Command-line interface (CLI) for Gitingest."""

# pylint: disable=no-value-for-parameter
from __future__ import annotations

import asyncio
from typing import TypedDict

import click
from typing_extensions import Unpack

from gitingest.config import MAX_FILE_SIZE, OUTPUT_FILE_NAME
from gitingest.entrypoint import ingest_async
from gitingest.schemas.pack_options import OutputStyle, PackOptions

# Import logging configuration first to intercept all logging
from gitingest.utils.logging_config import get_logger

# Initialize logger for this module
logger = get_logger(__name__)


class _CLIArgs(TypedDict):
    source: str
    max_size: int
    exclude_pattern: tuple[str, ...]
    include_pattern: tuple[str, ...]
    branch: str | None
    include_gitignored: bool
    include_submodules: bool
    token: str | None
    output: str | None
    output_style: str
    compress: bool
    remove_comments: bool
    remove_empty_lines: bool
    show_line_numbers: bool
    output_parsable: bool
    file_summary: bool
    directory_structure: bool


def _build_pack_options(
    *,
    output_style: str,
    compress: bool,
    remove_comments: bool,
    remove_empty_lines: bool,
    show_line_numbers: bool,
    output_parsable: bool,
    file_summary: bool,
    directory_structure: bool,
) -> PackOptions:
    return PackOptions(
        output_style=OutputStyle(output_style),
        compress=compress,
        remove_comments=remove_comments,
        remove_empty_lines=remove_empty_lines,
        show_line_numbers=show_line_numbers,
        output_parsable=output_parsable,
        file_summary=file_summary,
        directory_structure=directory_structure,
    )


@click.command()
@click.argument("source", type=str, default=".")
@click.option(
    "--max-size",
    "-s",
    default=MAX_FILE_SIZE,
    show_default=True,
    help="Maximum file size to process in bytes",
)
@click.option("--exclude-pattern", "-e", multiple=True, help="Shell-style patterns to exclude.")
@click.option(
    "--include-pattern",
    "-i",
    multiple=True,
    help="Shell-style patterns to include.",
)
@click.option("--branch", "-b", default=None, help="Branch to clone and ingest")
@click.option(
    "--include-gitignored",
    is_flag=True,
    default=False,
    help="Include files matched by .gitignore and .gitingestignore",
)
@click.option(
    "--include-submodules",
    is_flag=True,
    help="Include repository's submodules in the analysis",
    default=False,
)
@click.option(
    "--token",
    "-t",
    envvar="GITHUB_TOKEN",
    default=None,
    help=(
        "GitHub personal access token (PAT) for accessing private repositories. "
        "If omitted, the CLI will look for the GITHUB_TOKEN environment variable."
    ),
)
@click.option(
    "--output",
    "-o",
    default=None,
    help="Output file path (default: digest.txt in current directory). Use '-' for stdout.",
)
@click.option(
    "--output-style",
    type=click.Choice(["digest", "xml", "markdown", "plain"], case_sensitive=False),
    default="digest",
    show_default=True,
    help="Output format. Non-digest values use the Repomix engine (requires Node.js).",
)
@click.option("--compress", is_flag=True, help="Repomix: compress code to signatures (advanced).")
@click.option("--remove-comments", is_flag=True, help="Repomix: strip comments from code.")
@click.option("--remove-empty-lines", is_flag=True, help="Repomix: remove blank lines.")
@click.option("--show-line-numbers", is_flag=True, help="Repomix: prefix lines with numbers.")
@click.option("--output-parsable", is_flag=True, help="Repomix: escape special characters for parsing.")
@click.option("--file-summary/--no-file-summary", default=True, help="Repomix: include file summary section.")
@click.option(
    "--directory-structure/--no-directory-structure",
    default=True,
    help="Repomix: include directory tree section.",
)
def main(**cli_kwargs: Unpack[_CLIArgs]) -> None:
    """Run the CLI entry point to analyze a repo / directory and dump its contents."""
    asyncio.run(_async_main(**cli_kwargs))


async def _async_main(
    source: str,
    *,
    max_size: int = MAX_FILE_SIZE,
    exclude_pattern: tuple[str, ...] | None = None,
    include_pattern: tuple[str, ...] | None = None,
    branch: str | None = None,
    include_gitignored: bool = False,
    include_submodules: bool = False,
    token: str | None = None,
    output: str | None = None,
    output_style: str = "digest",
    compress: bool = False,
    remove_comments: bool = False,
    remove_empty_lines: bool = False,
    show_line_numbers: bool = False,
    output_parsable: bool = False,
    file_summary: bool = True,
    directory_structure: bool = True,
) -> None:
    """Analyze a directory or repository and create a text dump of its contents."""
    try:
        exclude_patterns = set(exclude_pattern) if exclude_pattern else set()
        include_patterns = set(include_pattern) if include_pattern else set()
        pack_options = _build_pack_options(
            output_style=output_style,
            compress=compress,
            remove_comments=remove_comments,
            remove_empty_lines=remove_empty_lines,
            show_line_numbers=show_line_numbers,
            output_parsable=output_parsable,
            file_summary=file_summary,
            directory_structure=directory_structure,
        )

        output_target = output if output is not None else OUTPUT_FILE_NAME

        if pack_options.needs_repomix_engine():
            click.echo("Advanced Repomix options enabled; first run may take longer.", err=True)

        if output_target == "-":
            click.echo("Analyzing source, preparing output for stdout...", err=True)
        else:
            click.echo(f"Analyzing source, output will be written to '{output_target}'...", err=True)

        summary, _, _ = await ingest_async(
            source,
            max_file_size=max_size,
            include_patterns=include_patterns,
            exclude_patterns=exclude_patterns,
            branch=branch,
            include_gitignored=include_gitignored,
            include_submodules=include_submodules,
            token=token,
            output=output_target,
            pack_options=pack_options,
        )
    except Exception as exc:
        click.echo(f"Error: {exc}", err=True)
        raise click.Abort from exc

    if output_target == "-":
        click.echo("\n--- Summary ---", err=True)
        click.echo(summary, err=True)
        click.echo("--- End Summary ---", err=True)
        click.echo("Analysis complete! Output sent to stdout.", err=True)
    else:
        click.echo(f"Analysis complete! Output written to: {output_target}")
        click.echo("\nSummary:")
        click.echo(summary)


if __name__ == "__main__":
    main()
