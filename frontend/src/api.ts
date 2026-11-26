export type MetricValue = string | number | boolean | null;

export interface StatusResponse {
  modem_reachable: boolean | null;
  internet_available: boolean | null;
  last_sample_at: string | null;
  metrics: Record<string, MetricValue>;
  retention_days: number;
  probe_interval_seconds: number;
}

export interface Sample {
  timestamp: string;
  modem_reachable: boolean;
  metrics: Record<string, MetricValue>;
}

export interface Probe {
  timestamp: string;
  name: string;
  probe_name?: string | null;
  success: boolean;
  error: string | null;
}

interface Page<T> {
  items: T[];
  limit: number;
  offset: number;
}

export interface Incident {
  id: number | null;
  started_at: string;
  recovered_at: string | null;
  incident_type: string;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export class ApiClient {
  constructor(private readonly token: string) {}

  async getStatus(): Promise<StatusResponse> {
    return this.request<StatusResponse>('/api/v1/status');
  }

  async getSamples(start: Date, end: Date): Promise<Sample[]> {
    return this.getPages<Sample>('/api/v1/samples', start, end);
  }

  async getProbes(start: Date, end: Date): Promise<Probe[]> {
    return this.getPages<Probe>('/api/v1/probes', start, end);
  }

  async getIncidents(start: Date, end: Date): Promise<Incident[]> {
    return this.getPages<Incident>('/api/v1/incidents', start, end);
  }

  async exportCsv(
    kind: 'samples' | 'incidents',
    start: Date,
    end: Date,
  ): Promise<Blob> {
    const query = this.rangeQuery(start, end);
    query.set('kind', kind);
    const response = await this.requestResponse(`/api/v1/export.csv?${query}`);
    return response.blob();
  }

  private async getPages<T>(
    path: string,
    start: Date,
    end: Date,
  ): Promise<T[]> {
    const results: T[] = [];
    const limit = 1000;
    let offset = 0;
    while (true) {
      const query = this.rangeQuery(start, end);
      query.set('limit', String(limit));
      query.set('offset', String(offset));
      const page = await this.request<Page<T>>(`${path}?${query}`);
      results.push(...page.items);
      if (page.items.length < limit) return results;
      offset += page.items.length;
    }
  }

  private rangeQuery(start: Date, end: Date): URLSearchParams {
    const query = new URLSearchParams({
      start: start.toISOString(),
      end: end.toISOString(),
    });
    return query;
  }

  private async request<T>(path: string): Promise<T> {
    const response = await this.requestResponse(path);
    return (await response.json()) as T;
  }

  private async requestResponse(path: string): Promise<Response> {
    let response: Response;
    try {
      response = await fetch(path, {
        headers: {
          Accept: path.includes('export.csv') ? 'text/csv' : 'application/json',
          Authorization: `Bearer ${this.token}`,
        },
        credentials: 'same-origin',
      });
    } catch {
      throw new ApiError('Unable to reach the local monitoring service.', 0);
    }

    if (!response.ok) {
      if (response.status === 401) {
        throw new ApiError('The API token was not accepted.', 401);
      }
      if (response.status === 422) {
        throw new ApiError('The selected date range is not available.', 422);
      }
      throw new ApiError(
        `The monitoring service returned an error (HTTP ${response.status}).`,
        response.status,
      );
    }
    return response;
  }
}
