import time

from django.core.management.base import BaseCommand

from chat.knowledge_jobs import process_next_job


class Command(BaseCommand):
    help = "Process queued knowledge-base ingestion jobs. Run as a separate worker process."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Process at most one job and exit.")
        parser.add_argument("--poll-seconds", type=float, default=2.0, help="Queue polling interval in worker mode.")

    def handle(self, *args, **options):
        while True:
            job_id = process_next_job()
            if job_id is not None:
                self.stdout.write(f"Processed knowledge ingestion job {job_id}.")
            elif options["once"]:
                self.stdout.write("No queued knowledge ingestion jobs.")
                return
            else:
                time.sleep(max(options["poll_seconds"], 0.2))
            if options["once"]:
                return
