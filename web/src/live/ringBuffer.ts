/**
 * Buffer circular de capacidade fixa. A memória é alocada uma vez; quando cheio, cada
 * inserção sobrescreve o item mais antigo. Um feed que recebe eventos por horas não cresce.
 */
export class RingBuffer<T> {
  private readonly slots: (T | undefined)[];
  private start = 0;
  private count = 0;
  evicted = 0;

  constructor(readonly capacity: number) {
    if (!Number.isInteger(capacity) || capacity < 1) {
      throw new RangeError("capacidade deve ser um inteiro positivo");
    }
    this.slots = new Array<T | undefined>(capacity);
  }

  get size(): number {
    return this.count;
  }

  push(item: T): void {
    const index = (this.start + this.count) % this.capacity;
    this.slots[index] = item;
    if (this.count < this.capacity) {
      this.count += 1;
    } else {
      this.start = (this.start + 1) % this.capacity;
      this.evicted += 1;
    }
  }

  /** Itens do mais novo para o mais antigo. */
  newest(limit: number = this.count): T[] {
    const total = Math.min(Math.max(limit, 0), this.count);
    const result: T[] = [];
    for (let offset = 1; offset <= total; offset += 1) {
      const item = this.slots[(this.start + this.count - offset) % this.capacity];
      if (item !== undefined) {
        result.push(item);
      }
    }
    return result;
  }
}
