import { createHash, randomUUID } from 'node:crypto';

export const hash = (value: string | Uint8Array) => createHash('sha256').update(value).digest('hex');

/** A single table holds reviewed controls, fenced intents, and append-only receipts. */
export function createDynamoStore({ send, tableName, deploymentId,
  clock = () => new Date(), leaseSeconds = 180, receiptRetentionDays = 30 }) {
  if (!tableName || !/^[a-z][a-z0-9-]{2,39}$/.test(deploymentId ?? '') ||
      !Number.isInteger(leaseSeconds) || leaseSeconds < 180 ||
      !Number.isInteger(receiptRetentionDays) || receiptRetentionDays < 1 || receiptRetentionDays > 90) {
    throw new Error('INVALID_STORE_CONFIGURATION');
  }
  const locks = new Map<string, string>();
  const seconds = () => Math.floor(clock().getTime() / 1000);
  // Do not include period or deployment in a lock key: writers sharing a table must serialize a user.
  const stateKey = (key: string) => ({ PK: `STATE#${hash(key)}`, SK: 'CURRENT' });
  const lockKey = (key: string) => ({ PK: `LOCK#${hash(key)}`, SK: 'LEASE' });
  const runKey = (runId: string, SK = 'PROGRESS') => ({ PK: `RUN#${deploymentId}#${runId}`, SK });
  const get = async (Key: { PK: string; SK: string }) => (await send('Get', { TableName: tableName, Key, ConsistentRead: true })).Item;
  const condition = (key: string) => {
    const owner = locks.get(key);
    if (!owner) throw new Error('LEASE_REQUIRED');
    return { TableName: tableName, Key: lockKey(key),
      ConditionExpression: 'leaseOwner = :owner AND leaseExpiresAt > :now',
      ExpressionAttributeValues: { ':owner': owner, ':now': seconds() } };
  };
  return {
    async getControl() {
      return (await get({ PK: `CONTROL#${deploymentId}`, SK: 'REVIEWED' }))?.document;
    },
    async getControlVersion(controlHash: string) {
      if (!/^[a-f0-9]{64}$/.test(controlHash ?? '')) throw new Error('INVALID_CONTROL_HASH');
      return (await get({ PK: `CONTROL#${deploymentId}`, SK: `MANIFEST#${controlHash}` }))?.document;
    },
    async getControlPart(partHash: string) {
      if (!/^[a-f0-9]{64}$/.test(partHash)) throw new Error('INVALID_CONTROL_PART');
      return (await get({ PK: `CONTROL#${deploymentId}`, SK: `PART#${partHash}` }))?.document;
    },
    async getRun(runId: string) { return await get(runKey(runId)); },
    async cancelRun(runId: string) {
      await send('Update', { TableName: tableName, Key: runKey(runId),
        UpdateExpression: 'SET cancelled = :cancelled, updatedAt = :now',
        ConditionExpression: 'attribute_exists(PK)',
        ExpressionAttributeValues: { ':cancelled': true, ':now': clock().toISOString() } });
    },
    async createRun(run) {
      try {
        await send('Put', { TableName: tableName, Item: { ...runKey(run.runId), ...run,
          cursor: 0, completed: 0, succeeded: 0, attention: 0,
          expiresAt: Math.floor(Date.parse(run.validUntil) / 1000) + receiptRetentionDays * 86400 },
          ConditionExpression: 'attribute_not_exists(PK)' });
      } catch (error) { if (error.name !== 'ConditionalCheckFailedException') throw error; }
      return await get(runKey(run.runId));
    },
    async setRunCursor(runId: string, cursor: number, leaseKey: string) {
      await send('TransactWrite', { TransactItems: [
        { ConditionCheck: condition(leaseKey) },
        { Update: { TableName: tableName, Key: runKey(runId),
          UpdateExpression: 'SET #cursor = :cursor, updatedAt = :now',
          ConditionExpression: 'attribute_exists(PK) AND #cursor <= :cursor',
          ExpressionAttributeNames: { '#cursor': 'cursor' },
          ExpressionAttributeValues: { ':cursor': cursor, ':now': clock().toISOString() } } },
      ] });
    },
    async getMemberResult(runId: string, index: number) { return await get(runKey(runId, `MEMBER#${index}`)); },
    async completeMember(runId: string, index: number, outcome: { ok: boolean; [field: string]: unknown }) {
      const run = await get(runKey(runId));
      if (!run) throw new Error('RUN_NOT_FOUND');
      try {
        await send('TransactWrite', { TransactItems: [
          { Put: { TableName: tableName, Item: { ...runKey(runId, `MEMBER#${index}`), ...outcome,
            checkedAt: clock().toISOString(), expiresAt: run.expiresAt },
            ConditionExpression: 'attribute_not_exists(PK)' } },
          { Update: { TableName: tableName, Key: runKey(runId),
            UpdateExpression: 'SET updatedAt = :now ADD completed :one, succeeded :success, attention :attention',
            ConditionExpression: 'attribute_exists(PK)',
            ExpressionAttributeValues: { ':now': clock().toISOString(), ':one': 1,
              ':success': outcome.ok ? 1 : 0, ':attention': outcome.ok ? 0 : 1 } } },
        ] });
        return true;
      } catch (error) {
        if (error.name === 'TransactionCanceledException' && await get(runKey(runId, `MEMBER#${index}`))) return false;
        throw error;
      }
    },
    async getRetry(runId: string, index: number) { return (await get(runKey(runId, `RETRY#${index}`)))?.notBefore; },
    async putRetry(runId: string, index: number, notBefore: string) {
      const run = await get(runKey(runId));
      if (!run) throw new Error('RUN_NOT_FOUND');
      await send('Put', { TableName: tableName, Item: { ...runKey(runId, `RETRY#${index}`), notBefore,
        expiresAt: run.expiresAt } });
    },
    async pauseRun(runId: string, notBefore: string) {
      try {
        await send('Update', { TableName: tableName, Key: runKey(runId),
          UpdateExpression: 'SET notBefore = :until',
          ConditionExpression: 'attribute_exists(PK) AND (attribute_not_exists(notBefore) OR notBefore < :until)',
          ExpressionAttributeValues: { ':until': notBefore } });
      } catch (error) { if (error.name !== 'ConditionalCheckFailedException') throw error; }
    },
    async getState(key: string) { return (await get(stateKey(key)))?.payload; },
    async assertLock(key: string) {
      const expected = condition(key);
      const current = await get(lockKey(key));
      if (current?.leaseOwner !== expected.ExpressionAttributeValues[':owner'] ||
          !(current.leaseExpiresAt > seconds())) throw new Error('LEASE_LOST');
    },
    async putState(key: string, payload: unknown) {
      await send('TransactWrite', { TransactItems: [
        { ConditionCheck: condition(key) },
        { Put: { TableName: tableName, Item: { ...stateKey(key), payload,
          updatedAt: clock().toISOString() } } },
      ] });
    },
    async transitionState(key: string, { previous, next }) {
      if (!previous || !next || !/^[a-f0-9]{64}$/.test(previous.enrollmentHash ?? '') ||
          !/^[a-f0-9]{64}$/.test(next.enrollmentHash ?? '') || previous.enrollmentHash === next.enrollmentHash) {
        throw new Error('INVALID_STATE_TRANSITION');
      }
      await send('TransactWrite', { TransactItems: [
        { ConditionCheck: condition(key) },
        { Put: { TableName: tableName, Item: { ...stateKey(key), payload: next,
          updatedAt: clock().toISOString() }, ConditionExpression: '#payload = :previous',
          ExpressionAttributeNames: { '#payload': 'payload' }, ExpressionAttributeValues: { ':previous': previous } } },
        { Put: { TableName: tableName, Item: { PK: stateKey(key).PK, SK: `ARCHIVE#${previous.enrollmentHash}`,
          payload: previous, archivedAt: clock().toISOString() }, ConditionExpression: 'attribute_not_exists(PK)' } },
      ] });
    },
    async putReceipt(receipt: unknown) {
      // UUID append keys prevent a duplicate invocation from erasing an earlier receipt.
      await send('Put', { TableName: tableName,
        Item: { PK: `RECEIPT#${deploymentId}`, SK: `${clock().toISOString()}#${randomUUID()}`,
          payload: receipt, expiresAt: seconds() + receiptRetentionDays * 86400 },
        ConditionExpression: 'attribute_not_exists(PK)' });
    },
    async withLock<T>(key: string, fn: () => T | Promise<T>) {
      if (locks.has(key)) throw new Error('REENTRANT_LOCK');
      const owner = randomUUID();
      try {
        await send('Put', { TableName: tableName,
          Item: { ...lockKey(key), leaseOwner: owner, leaseExpiresAt: seconds() + leaseSeconds },
          ConditionExpression: 'attribute_not_exists(PK) OR leaseExpiresAt <= :now',
          ExpressionAttributeValues: { ':now': seconds() } });
      } catch (error) {
        if (error.name === 'ConditionalCheckFailedException') throw new Error('LEASE_BUSY');
        throw error;
      }
      locks.set(key, owner);
      try { return await fn(); }
      finally {
        locks.delete(key);
        try {
          await send('Delete', { TableName: tableName, Key: lockKey(key),
            ConditionExpression: 'leaseOwner = :owner', ExpressionAttributeValues: { ':owner': owner } });
        } catch { /* A failed release safely leaves the lease until expiry. */ }
      }
    },
  };
}
