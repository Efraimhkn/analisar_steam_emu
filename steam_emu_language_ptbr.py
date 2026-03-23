#!/usr/bin/env python3
"""
steam_emu_language_ptbr.py
==========================

Script profissional para localizar, analisar e ajustar automaticamente o
idioma de arquivos de configuração de emuladores Steam para "pt-br".

Autor: OpenAI - GPT-5.2-Codex
Versão: 1.0.0

Uso:
    python steam_emu_language_ptbr.py "C:\\Caminho\\dos\\jogos" --dry-run
    python steam_emu_language_ptbr.py /home/user/Games --verbose
    python steam_emu_language_ptbr.py

Instruções rápidas:
    - Informe o diretório raiz a ser analisado; se omitido, o diretório atual
      será utilizado.
    - Use --dry-run para simular alterações sem modificar arquivos.
    - Use --verbose para registrar detalhes de cada arquivo processado.
    - O log detalhado será salvo em "steam_emu_language.log".
"""

from __future__ import annotations

import argparse
import configparser
import logging
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

SCRIPT_VERSION = "1.0.0"
LOG_FILE_NAME = "steam_emu_language.log"
BACKUP_SUFFIX = ".bak"
TARGET_LANGUAGE = "pt-br"
DEFAULT_SECTION_CANDIDATES = ("Steam", "Interface", "Language")
LANGUAGE_KEYS = {
    "language",
    "lang",
    "languagecode",
    "steamlanguage",
    "forcelanguage",
    "translate",
    "translation",
    "locale",
    "localization",
}
SUPPORTED_ENCODINGS = (
    "utf-8",
    "utf-8-sig",
    "cp1252",
    "latin-1",
)


class ConsoleColors:
    """Códigos ANSI para saída colorida no console."""

    RESET = "\033[0m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    CYAN = "\033[36m"


class ColorFormatter(logging.Formatter):
    """Formatter para colorir mensagens no console conforme o nível."""

    LEVEL_COLORS = {
        logging.DEBUG: ConsoleColors.CYAN,
        logging.INFO: ConsoleColors.GREEN,
        logging.WARNING: ConsoleColors.YELLOW,
        logging.ERROR: ConsoleColors.RED,
        logging.CRITICAL: ConsoleColors.RED,
    }

    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        if not sys.stdout.isatty():
            return message
        color = self.LEVEL_COLORS.get(record.levelno, ConsoleColors.RESET)
        return f"{color}{message}{ConsoleColors.RESET}"


class IniConfigParser(configparser.ConfigParser):
    """ConfigParser com preservação de caixa nas chaves."""

    optionxform = str


@dataclass
class FileProcessingResult:
    """Resultado do processamento individual de um arquivo."""

    path: Path
    status: str
    message: str = ""
    modified: bool = False
    already_ptbr: bool = False
    had_language_key: bool = False
    added_language_key: bool = False
    backup_created: bool = False


@dataclass
class ProcessingReport:
    """Acumulador de estatísticas finais da execução."""

    analyzed: int = 0
    modified: int = 0
    already_ptbr: int = 0
    errors: int = 0
    modified_files: list[Path] = field(default_factory=list)
    files_without_language_option: list[Path] = field(default_factory=list)


class ProgressBar:
    """Barra de progresso textual, sem dependências externas."""

    def __init__(self, total: int, enabled: bool = True) -> None:
        self.total = max(total, 0)
        self.enabled = enabled and sys.stdout.isatty() and self.total > 0
        self.current = 0

    def update(self, step: int = 1) -> None:
        if not self.enabled:
            return
        self.current += step
        width = 30
        ratio = min(self.current / self.total, 1.0)
        done = int(width * ratio)
        bar = "#" * done + "-" * (width - done)
        print(
            f"\r[{bar}] {self.current}/{self.total} ({ratio * 100:5.1f}%)",
            end="",
            flush=True,
        )
        if self.current >= self.total:
            print()


class SteamEmuLanguageUpdater:
    """Responsável por localizar e atualizar arquivos de configuração."""

    def __init__(self, root_path: Path, dry_run: bool = False, verbose: bool = False) -> None:
        self.root_path = root_path
        self.dry_run = dry_run
        self.verbose = verbose
        self.logger = logging.getLogger("steam_emu_language")

    def find_candidate_files(self) -> list[Path]:
        """Retorna todos os arquivos cujo nome remete a steam_emu."""
        candidates: list[Path] = []
        for path in self.root_path.rglob("*"):
            if not path.is_file():
                continue
            lower_name = path.name.lower()
            if lower_name == "steam_emu.ini" or "steam_emu" in lower_name:
                candidates.append(path)
        return sorted(candidates)

    def process_files(self, files: Iterable[Path]) -> ProcessingReport:
        """Processa a lista de arquivos e retorna um relatório consolidado."""
        file_list = list(files)
        report = ProcessingReport()
        progress = ProgressBar(total=len(file_list), enabled=not self.verbose)

        for file_path in file_list:
            result = self.process_single_file(file_path)
            report.analyzed += 1

            if result.modified:
                report.modified += 1
                report.modified_files.append(result.path)
            if result.already_ptbr:
                report.already_ptbr += 1
            if result.added_language_key:
                report.files_without_language_option.append(result.path)
            if result.status == "error":
                report.errors += 1

            progress.update()

        return report

    def process_single_file(self, file_path: Path) -> FileProcessingResult:
        """Processa um único arquivo INI de forma robusta."""
        if self.verbose:
            self.logger.info("Processando arquivo: %s", file_path)

        try:
            raw_text, encoding = self._read_text_with_fallback(file_path)
        except Exception as exc:  # noqa: BLE001 - robustez intencional
            message = f"Falha ao ler arquivo: {exc}"
            self.logger.error("%s -> %s", file_path, message)
            return FileProcessingResult(path=file_path, status="error", message=message)

        parser = IniConfigParser(interpolation=None, strict=False)
        parser.optionxform = str

        normalized_text = self._normalize_ini_text(raw_text)

        try:
            parser.read_string(normalized_text)
        except (configparser.Error, ValueError) as exc:
            message = f"Arquivo INI inválido/corrompido: {exc}"
            self.logger.error("%s -> %s", file_path, message)
            return FileProcessingResult(path=file_path, status="error", message=message)

        language_keys_found = self._find_language_keys(parser)
        modified = False
        already_ptbr = False
        added_language_key = False

        if language_keys_found:
            for section, key in language_keys_found:
                current_value = parser.get(section, key, fallback="")
                if current_value.strip().lower() == TARGET_LANGUAGE:
                    already_ptbr = True
                    if self.verbose:
                        self.logger.info(
                            "Idioma já configurado como %s em [%s] %s (%s)",
                            TARGET_LANGUAGE,
                            section,
                            key,
                            file_path,
                        )
                    continue

                parser.set(section, key, TARGET_LANGUAGE)
                modified = True
                self.logger.info(
                    "Atualizado [%s] %s para %s em %s",
                    section,
                    key,
                    TARGET_LANGUAGE,
                    file_path,
                )
        else:
            section_name = self._resolve_target_section(parser)
            if not parser.has_section(section_name):
                parser.add_section(section_name)
            parser.set(section_name, "Language", TARGET_LANGUAGE)
            modified = True
            added_language_key = True
            self.logger.info(
                "Chave de idioma adicionada em [%s] para %s",
                section_name,
                file_path,
            )

        if not modified:
            status = "unchanged"
            message = "Nenhuma alteração necessária."
            return FileProcessingResult(
                path=file_path,
                status=status,
                message=message,
                modified=False,
                already_ptbr=already_ptbr,
                had_language_key=bool(language_keys_found),
                added_language_key=False,
            )

        rendered_text = self._render_ini(parser)
        result = FileProcessingResult(
            path=file_path,
            status="modified",
            message="Arquivo atualizado com sucesso.",
            modified=True,
            already_ptbr=already_ptbr,
            had_language_key=bool(language_keys_found),
            added_language_key=added_language_key,
        )

        if self.dry_run:
            self.logger.info("[DRY-RUN] Alterações simuladas em %s", file_path)
            return result

        try:
            self._create_backup(file_path)
            result.backup_created = True
            file_path.write_text(rendered_text, encoding=encoding, newline="\n")
        except PermissionError as exc:
            message = f"Permissão negada ao gravar backup/arquivo: {exc}"
            self.logger.error("%s -> %s", file_path, message)
            return FileProcessingResult(path=file_path, status="error", message=message)
        except OSError as exc:
            message = f"Falha ao gravar arquivo atualizado: {exc}"
            self.logger.error("%s -> %s", file_path, message)
            return FileProcessingResult(path=file_path, status="error", message=message)

        return result

    @staticmethod
    def _normalize_ini_text(content: str) -> str:
        """Normaliza o texto para facilitar o parsing de INIs incompletos."""
        stripped = content.lstrip("\ufeff\n\r\t ")
        if stripped.startswith("["):
            return content
        return "[DEFAULT]\n" + content

    @staticmethod
    def _render_ini(parser: IniConfigParser) -> str:
        """Serializa o parser para texto INI."""
        from io import StringIO

        buffer = StringIO()
        parser.write(buffer)
        return buffer.getvalue()

    @staticmethod
    def _find_language_keys(parser: IniConfigParser) -> list[tuple[str, str]]:
        """Localiza chaves relacionadas a idioma em qualquer seção."""
        matches: list[tuple[str, str]] = []
        all_sections = list(parser.sections())
        if parser.defaults():
            all_sections.insert(0, parser.default_section)

        for section in all_sections:
            items = parser.defaults().items() if section == parser.default_section else parser.items(section)
            for key, _value in items:
                if key.lower() in LANGUAGE_KEYS:
                    matches.append((section, key))
        return matches

    @staticmethod
    def _resolve_target_section(parser: IniConfigParser) -> str:
        """Escolhe a seção mais apropriada para adicionar Language=pt-br."""
        existing_sections = {section.lower(): section for section in parser.sections()}
        for candidate in DEFAULT_SECTION_CANDIDATES:
            match = existing_sections.get(candidate.lower())
            if match:
                return match
        if "steam" in existing_sections:
            return existing_sections["steam"]
        if "interface" in existing_sections:
            return existing_sections["interface"]
        return "Interface"

    @staticmethod
    def _read_text_with_fallback(file_path: Path) -> tuple[str, str]:
        """Lê arquivo tentando encodings conhecidos antes de desistir."""
        errors: list[str] = []
        for encoding in SUPPORTED_ENCODINGS:
            try:
                return file_path.read_text(encoding=encoding), encoding
            except UnicodeDecodeError as exc:
                errors.append(f"{encoding}: {exc}")
            except OSError:
                raise
        raise UnicodeDecodeError(
            "unsupported",
            b"",
            0,
            1,
            "; ".join(errors) or "nenhum encoding suportado conseguiu ler o arquivo",
        )

    @staticmethod
    def _create_backup(file_path: Path) -> Path:
        """Cria backup simples ao lado do arquivo original."""
        backup_path = file_path.with_name(file_path.name + BACKUP_SUFFIX)
        shutil.copy2(file_path, backup_path)
        return backup_path


def configure_logging(verbose: bool) -> None:
    """Configura logging em arquivo e console."""
    logger = logging.getLogger("steam_emu_language")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    file_handler = logging.FileHandler(LOG_FILE_NAME, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    )

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    console_handler.setFormatter(ColorFormatter("%(levelname)s: %(message)s"))

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)


def parse_args(argv: Optional[Iterable[str]] = None) -> argparse.Namespace:
    """Processa argumentos de linha de comando."""
    parser = argparse.ArgumentParser(
        description=(
            "Analisa recursivamente arquivos steam_emu*.ini e ajusta o idioma "
            'para "pt-br".'
        )
    )
    parser.add_argument(
        "root_path",
        nargs="?",
        default=".",
        help="Caminho da pasta raiz a ser analisada. Padrão: diretório atual.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simula as alterações sem modificar os arquivos.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Exibe detalhes de cada arquivo processado no console.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {SCRIPT_VERSION}",
    )
    return parser.parse_args(list(argv) if argv is not None else None)


def validate_root_path(root_path: Path) -> None:
    """Valida se o diretório raiz existe e é acessível."""
    if not root_path.exists():
        raise FileNotFoundError(f"O caminho informado não existe: {root_path}")
    if not root_path.is_dir():
        raise NotADirectoryError(f"O caminho informado não é uma pasta: {root_path}")


def print_report(report: ProcessingReport, dry_run: bool) -> None:
    """Exibe relatório final consolidado no console."""
    mode_label = "SIMULAÇÃO" if dry_run else "EXECUÇÃO"
    print(f"\n=== RELATÓRIO FINAL ({mode_label}) ===")
    print(f"Total de arquivos analisados: {report.analyzed}")
    print(f"Total de arquivos modificados: {report.modified}")
    print(f"Total de arquivos que já estavam em pt-br: {report.already_ptbr}")
    print(f"Total de erros: {report.errors}")

    print("\nArquivos modificados:")
    if report.modified_files:
        for path in report.modified_files:
            print(f"  - {path}")
    else:
        print("  - Nenhum arquivo modificado.")

    print("\nArquivos sem opção de idioma prévia:")
    if report.files_without_language_option:
        for path in report.files_without_language_option:
            print(f"  - {path}")
    else:
        print("  - Todos os arquivos já continham alguma opção relacionada a idioma.")


def main(argv: Optional[Iterable[str]] = None) -> int:
    """Ponto de entrada principal do script."""
    args = parse_args(argv)
    configure_logging(args.verbose)
    logger = logging.getLogger("steam_emu_language")

    root_path = Path(args.root_path).expanduser().resolve()

    try:
        validate_root_path(root_path)
    except (FileNotFoundError, NotADirectoryError) as exc:
        logger.error("%s", exc)
        return 2

    updater = SteamEmuLanguageUpdater(
        root_path=root_path,
        dry_run=args.dry_run,
        verbose=args.verbose,
    )

    try:
        candidate_files = updater.find_candidate_files()
    except PermissionError as exc:
        logger.error("Permissão negada ao varrer diretórios: %s", exc)
        return 3
    except OSError as exc:
        logger.error("Erro ao percorrer diretórios: %s", exc)
        return 3

    if not candidate_files:
        logger.warning("Nenhum arquivo compatível com steam_emu foi encontrado em %s", root_path)
        print_report(ProcessingReport(), args.dry_run)
        return 0

    logger.info("%d arquivo(s) candidato(s) encontrado(s) em %s", len(candidate_files), root_path)

    report = updater.process_files(candidate_files)
    print_report(report, args.dry_run)

    return 0 if report.errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
