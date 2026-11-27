type SessionStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
const TOKEN_KEY = 'linkwatch.api-token';

export class TabSession {
  private pendingToken: string | null = null;

  constructor(private readonly storage: () => SessionStorage) {}

  begin(token: string): void {
    this.pendingToken = token;
  }

  confirm(): void {
    if (this.pendingToken === null) return;
    const token = this.pendingToken;
    this.pendingToken = null;
    this.storage().setItem(TOKEN_KEY, token);
  }

  restore(): string | null {
    return this.storage().getItem(TOKEN_KEY);
  }

  clear(): void {
    this.pendingToken = null;
    this.storage().removeItem(TOKEN_KEY);
  }
}
