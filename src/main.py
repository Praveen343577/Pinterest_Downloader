import sys
import time
import random
from preflight import run_checks
from parser import parse_links
from downloader import download_url
from organizer import organize_metadata
from logger import Logger
from dashboard import print_header, print_preflight_success, print_summary, DashboardManager, console
import config

def main():
    if not run_checks():
        sys.exit(1)
        
    valid_urls, invalid_urls, total_links = parse_links()
    total_detected = len(valid_urls) + len(invalid_urls)
    
    if not valid_urls:
        console.print("[red]No valid URLs found in Links.txt[/red]")
        sys.exit(1)
        
    session_logger = Logger(total_detected)
    
    print_header(total_links, len(valid_urls), session_logger.log_name)
    print_preflight_success("- gallery-dl verified\n- Required files present\n- Cookie.txt format & domain validated\n- Output directories mapped")
    
    for line_num, url in invalid_urls:
        session_logger.record({
            "url": url,
            "status": "INVALID_URL",
            "items_downloaded": 0,
            "error_message": "Failed domain/format validation check",
            "duration": 0.0
        })

    start_time = time.time()
    
    with DashboardManager(len(valid_urls)) as dash:
        failed_links = list(enumerate(valid_urls))
        
        for pass_num in range(1, getattr(config, 'MAX_RETRIES', 3) + 1):
            if not failed_links:
                break
                
            if pass_num > 1:
                dash.add_line_space()
                
            current_links = failed_links.copy()
            failed_links = []
            is_retry = (pass_num > 1)
            
            for i, (orig_i, item) in enumerate(current_links):
                url_str = item['url']
                force_flag = item['force']
                dash.new_link(orig_i, url_str, pass_num)
                
                def cb(count):
                    dash.update_item_count(count)
                    
                while True:
                    result = download_url(url_str, callback=cb, force=force_flag)
                    if result['items_downloaded'] > 0:
                        extracted_metadata, extra_videos = organize_metadata()
                        result['extracted_metadata'] = extracted_metadata
                        result['items_downloaded'] += extra_videos
                    else:
                        result['extracted_metadata'] = []
                    
                    status = result['status']
                    
                    if status in ['FAILED', 'TIMEOUT', 'HTTP_403']:
                        from network import wait_for_internet
                        if wait_for_internet(dash):
                            continue
                    break
                    
                session_logger.record(result)
                
                success = status in ['SUCCESS', 'EXISTS', 'EMPTY', 'FORCED']
                dash.complete_link(status, result['duration'], is_retry)
                dash.print_result(status, result['items_downloaded'], url_str)
                
                if not success and status != 'DEADLINK':
                    failed_links.append((orig_i, item))
                
                if i < len(current_links) - 1:
                    if status != 'EXISTS':
                        if (orig_i + 1) % config.SESSION_SIZE == 0:
                            cooldown_dur = random.uniform(config.MIN_COOLDOWN, config.MAX_COOLDOWN)
                            elapsed = 0
                            while elapsed < cooldown_dur:
                                dash.set_cooldown(cooldown_dur - elapsed, cooldown_dur)
                                time.sleep(1)
                                elapsed += 1
                        else:
                            delay_dur = random.uniform(config.MIN_DELAY, config.MAX_DELAY)
                            elapsed = 0
                            while elapsed < delay_dur:
                                dash.set_delay(delay_dur - elapsed)
                                time.sleep(0.1)
                                elapsed += 0.1

    session_logger.write()
    print_summary(time.time() - start_time, dash.success_count, dash.fail_count, dash.exists_count, dash.empty_count, dash.deadlink_count, dash.forced_count)
    # dash.flush_results()

if __name__ == "__main__":
    main()