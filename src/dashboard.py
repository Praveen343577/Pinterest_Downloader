import time
import math
from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, BarColumn, TextColumn
from rich.text import Text
from rich.live import Live
from rich.table import Table
from rich import box
import config

console = Console()

def print_header(total_links, unique_links, log_name):
    sessions = math.ceil(unique_links / config.SESSION_SIZE)
    console.print(f"\nTotal Links: {total_links} | Unique Links: {unique_links} | Total Sessions: {sessions}\n"
                  f"Log File: {log_name}\nSaved to: {config.OUTPUT_BASE}\n")

def print_preflight_success(msg):
    console.print(f"{msg}\n")

def print_summary(total_time, success, failed, exists, empty, deadlink, forced=0):
    if total_time > 3600:
        h = int(total_time // 3600)
        m = int((total_time % 3600) // 60)
        s = total_time % 60
        time_str = f"{h}hours {m}mins {s:.2f}seconds"
    elif total_time > 60:
        m = int(total_time // 60)
        s = total_time % 60
        time_str = f"{m}mins {s:.2f}seconds"
    else:
        time_str = f"{total_time:.2f}seconds"
        
    console.print(f"\nExecution complete in {time_str}\nSuccess: {success} | Failed: {failed} | exists: {exists} | empty: {empty} | deadlink: {deadlink} | forced: {forced}\n")
class DashboardManager:
    def __init__(self, total_links):
        self.total_links = total_links
        self.current_index = 0
        self.success_count = 0
        self.fail_count = 0
        self.exists_count = 0
        self.empty_count = 0
        self.deadlink_count = 0
        self.forced_count = 0
        self.current_url = ""
        self.link_items = 0
        self.link_start_time = 0
        self.session_pos = 1
        self.link_pos = 1
        self.total_start_time = time.time()
        self.durations = []
        self.delay_msg = ""
        self.pass_num = 1
        
        self.progress = Progress(
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
            TextColumn("{task.completed} / {task.total} links")
        )
        self.task_id = self.progress.add_task("Overall Progress", total=self.total_links, success=0, fail=0, exists=0, empty=0, deadlink=0, forced=0)
        self.live = Live(self.progress, console=console, refresh_per_second=4)
        self.results_log = []
        self._last_ui_update = 0.0

    def _build_grid(self):
        grid = Table.grid(expand=True)
        grid.add_column()
        
        grid.add_row(self.progress)
        
        stats_line = Text.from_markup(f"[green][SUCCESS : {self.success_count}][/green] [red][FAILED : {self.fail_count}][/red] [blue][EXISTS : {self.exists_count}][/blue] [cyan][EMPTY : {self.empty_count}][/cyan] [bright_black][DEADLINK : {self.deadlink_count}][/bright_black] [magenta][FORCED : {self.forced_count}][/magenta]")
        grid.add_row(stats_line)
        grid.add_row("")
        
        trunc_url = self.current_url[:80] + ("..." if len(self.current_url) > 80 else "")
        pass_str = f" (Pass {self.pass_num}/{config.MAX_RETRIES})" if hasattr(self, 'pass_num') and self.pass_num > 1 else ""
        grid.add_row(Text(f"Downloading{pass_str}: {trunc_url}", style="yellow"))
        
        grid.add_row("")
        
        elapsed = time.time() - self.link_start_time if self.link_start_time else 0
        ips = (self.link_items / elapsed) if elapsed > 0 else 0
        stats_str = f"DL: {self.link_items} items | {int(elapsed//60):02d}:{int(elapsed%60):02d} | {ips:.1f} items/sec | Session {self.session_pos} - Link {self.link_pos} / {config.SESSION_SIZE}"
        grid.add_row(Text(stats_str, style="magenta"))
        
        total_elapsed = time.time() - self.total_start_time
        if self.durations:
            avg_time = sum(self.durations) / len(self.durations)
            eta = avg_time * (self.total_links - self.current_index - 1)
            eta_str = f"{int(eta//60):02d}:{int(eta%60):02d}"
        else:
            eta_str = "--:--"
            
        overall_str = f"Total Time Elapsed: {int(total_elapsed//3600):02d}:{int((total_elapsed%3600)//60):02d}:{int(total_elapsed%60):02d} | ETA: {eta_str}"
        text_row = Text(overall_str, style="yellow")
        
        if self.delay_msg:
            if "internet" in self.delay_msg.lower():
                style = "bold red"
            elif "cooldown" in self.delay_msg.lower():
                style = "yellow"
            else:
                style = "yellow"
            text_row.append(f" | {self.delay_msg}", style=style)
            
        grid.add_row(text_row)
        
        if self.results_log:
            grid.add_row("")
            res_table = Table(show_header=True, expand=True, box=box.ROUNDED)
            res_table.add_column("Status", width=12, no_wrap=True)
            res_table.add_column("Items", justify="center", width=8, no_wrap=True)
            res_table.add_column("URL", ratio=1)
            
            for res in reversed(self.results_log):
                if res and isinstance(res, tuple) and len(res) == 3:
                    res_table.add_row(res[0], str(res[1]), res[2])
                else:
                    res_table.add_row("", "", "")
                    
            grid.add_row(res_table)
                
        return grid

    def update_display(self, force=False):
        now = time.monotonic()
        if not force and (now - self._last_ui_update) < 0.1:
            return
        self._last_ui_update = now
        self.live.update(self._build_grid())

    def __enter__(self):
        self.live.start()
        return self
        
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.update_display(force=True)
        self.live.stop()

    def new_link(self, index, url, pass_num=1):
        self.current_index = index
        self.current_url = url
        self.link_items = 0
        self.link_start_time = time.time()
        self.session_pos = (index // config.SESSION_SIZE) + 1
        self.link_pos = (index % config.SESSION_SIZE) + 1
        self.delay_msg = ""
        self.pass_num = pass_num
        self.update_display()

    def update_item_count(self, count):
        self.link_items = count
        self.update_display()

    def complete_link(self, status, duration, is_retry=False):
        if is_retry:
            if status == "SUCCESS":
                self.success_count += 1
                self.fail_count -= 1
            elif status == "EXISTS":
                self.exists_count += 1
                self.fail_count -= 1
            elif status == "EMPTY":
                self.empty_count += 1
                self.fail_count -= 1
            elif status == "DEADLINK":
                self.deadlink_count += 1
                self.fail_count -= 1
            elif status == "FORCED":
                self.forced_count += 1
                self.fail_count -= 1
        else:
            if status == "SUCCESS":
                self.success_count += 1
            elif status == "EXISTS":
                self.exists_count += 1
            elif status == "EMPTY":
                self.empty_count += 1
            elif status == "DEADLINK":
                self.deadlink_count += 1
            elif status == "FORCED":
                self.forced_count += 1
            else:
                self.fail_count += 1
        self.durations.append(duration)
        
        if is_retry:
            self.progress.update(self.task_id, success=self.success_count, fail=self.fail_count, exists=self.exists_count, empty=self.empty_count, deadlink=self.deadlink_count, forced=self.forced_count)
        else:
            self.progress.update(self.task_id, advance=1, success=self.success_count, fail=self.fail_count, exists=self.exists_count, empty=self.empty_count, deadlink=self.deadlink_count, forced=self.forced_count)
            
        self.update_display()

    def set_delay(self, remaining):
        self.delay_msg = f"Next link in {remaining:.1f}s..."
        self.update_display()

    def set_cooldown(self, remaining, total):
        self.delay_msg = f"Session cooldown - resuming in {int(remaining//60):02d}:{int(remaining%60):02d} of {int(total//60):02d}:{int(total%60):02d}"
        self.update_display()

    def set_pause(self, msg):
        self.delay_msg = msg
        self.update_display(force=True)

    def print_result(self, status, items, url):
        trunc_url = url[:80] + ("..." if len(url) > 80 else "")
        if status == "SUCCESS":
            status_text = f"[green]{status}[/green]"
        elif status == "EXISTS":
            status_text = f"[blue]{status}[/blue]"
        elif status == "EMPTY":
            status_text = f"[cyan]{status}[/cyan]"
        elif status == "FORCED":
            status_text = f"[magenta]{status}[/magenta]"
        elif status == "DEADLINK":
            status_text = f"[bright_black]{status}[/bright_black]"
        else:
            status_text = f"[red]{status}[/red]"
            
        self.results_log.append((status_text, items, trunc_url))
        
        if len(self.results_log) > 20:
            self.results_log.pop(0)
            
        self.update_display()

    def add_line_space(self):
        self.results_log.append(("", "", ""))
        if len(self.results_log) > 20:
            self.results_log.pop(0)
        self.update_display()
