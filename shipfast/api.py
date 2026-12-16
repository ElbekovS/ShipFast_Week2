"""T7: client for the partner API (timeouts, retries, caching, pagination)."""
import time
from datetime import timedelta

import requests

RETRY_STATUSES = {429, 500, 502, 503, 504}


class ApiError(Exception):
    def __init__(self, status=None, message=None):
        super().__init__(message or f"API request failed (status: {status})")
        self.status = status 


class ApiClient:
    def __init__(self, base_url, api_key, timeout=2.0, max_retries=4, backoff=0.5,
                 sleep=time.sleep):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.sleep = sleep
        self.session = requests.Session()
        self._rates = {}  

    def get_json(self, path, params=None):
        for attempt in range(self.max_retries + 1):
            wait = self.backoff * 2 ** attempt
            try:
                response = self.session.get(
                    self.base_url + path,
                    params=params,
                    headers={"X-API-Key": self.api_key},
                    timeout=self.timeout,
                )
            except (requests.Timeout, requests.ConnectionError):
                status = None
            else:
                status = response.status_code
                if status == 200:
                    return response.json()
                if status not in RETRY_STATUSES:
                    raise ApiError(status)  
                if "Retry-After" in response.headers:
                    wait = float(response.headers["Retry-After"])

            if attempt < self.max_retries: 
                self.sleep(wait)

        raise ApiError(status)

    def get_rates(self, day):
        if day not in self._rates:
            self._rates[day] = self._fetch_rates(day)
        return self._rates[day]

    def _fetch_rates(self, day):
        for days_back in range(8):
            date_text = (day - timedelta(days=days_back)).isoformat()
            try:
                return self.get_json("/rates", {"date": date_text})["rates"]
            except ApiError as error:
                if error.status != 404:
                    raise
        raise ApiError(404, f"no rates for {day} or the 7 days before it")

    def get_rate(self, day, currency) -> float:
        if currency == "USD":
            return 1.0
        return float(self.get_rates(day)[currency])

    def get_all_customers(self) -> list:
        customers, page = [], 1
        while page is not None:
            data = self.get_json("/customers", {"page": page})
            customers.extend(data["items"])
            page = data["next_page"]
        return customers
