"use client"

import { useCallback, useEffect, useRef, useState } from "react"

type CacheEntry<TPage> = {
  page: TPage
  fetchedAt: number
}

type InFlightEntry<TPage> = {
  promise: Promise<TPage>
  controller: AbortController
}

type ResourceState<TPage> = {
  scopeKey: string | number | null
  displayPage: TPage | null
  error: unknown
  isFetching: boolean
  generation: number
}

export type UsePaginatedResourceOptions<
  TQuery extends { pageIndex: number; pageSize: number },
  TPage,
> = {
  scopeKey: string | number | null
  enabled: boolean
  query: TQuery
  buildKey: (query: TQuery) => string
  fetcher: (query: TQuery, signal?: AbortSignal) => Promise<TPage>
  getTotal: (page: TPage) => number
  ttlMs?: number
  maxEntries?: number
}

export type UsePaginatedResourceResult<TPage> = {
  page: TPage | null
  error: unknown
  isInitialLoading: boolean
  isFetching: boolean
  generation: number
  invalidationCount: number
  prefetchPage: (targetIndex: number) => void
  setPageOptimistic: (updater: (current: TPage) => TPage) => void
  invalidateAndReload: () => void
}

const DEFAULT_TTL_MS = 30_000
const DEFAULT_MAX_ENTRIES = 50
const scopeCaches = new Map<string, Map<string, CacheEntry<unknown>>>()
const scopeEpochs = new Map<string, number>()
const scopeInvalidationListeners = new Map<string, Set<() => void>>()

function getScopeCache<TPage>(scopeKey: string | number | null): Map<string, CacheEntry<TPage>> {
  const key = scopeKey === null ? "__null__" : String(scopeKey)
  let cache = scopeCaches.get(key)
  if (!cache) {
    cache = new Map()
    scopeCaches.set(key, cache)
  }
  return cache as Map<string, CacheEntry<TPage>>
}

function getScopeEpoch(scopeKey: string | number | null): number {
  if (scopeKey === null) return 0
  return scopeEpochs.get(String(scopeKey)) ?? 0
}

export function invalidatePaginatedScope(scopeKey: string | number | null): void {
  if (scopeKey === null) return
  const key = String(scopeKey)
  scopeCaches.get(key)?.clear()
  scopeEpochs.set(key, (scopeEpochs.get(key) ?? 0) + 1)
  const listeners = scopeInvalidationListeners.get(key)
  if (!listeners) return
  for (const listener of listeners) {
    listener()
  }
}

export function usePaginatedResource<
  TQuery extends { pageIndex: number; pageSize: number },
  TPage,
>({
  scopeKey,
  enabled,
  query,
  buildKey,
  fetcher,
  getTotal,
  ttlMs = DEFAULT_TTL_MS,
  maxEntries = DEFAULT_MAX_ENTRIES,
}: UsePaginatedResourceOptions<TQuery, TPage>): UsePaginatedResourceResult<TPage> {
  const [reloadTick, setReloadTick] = useState(0)
  const [epoch, setEpoch] = useState(() => getScopeEpoch(scopeKey))
  const [state, setState] = useState<ResourceState<TPage>>({
    scopeKey,
    displayPage: null,
    error: null,
    isFetching: false,
    generation: 0,
  })

  const inFlightRef = useRef<Map<string, InFlightEntry<TPage>>>(new Map())
  const scopeRef = useRef<string | number | null>(scopeKey)
  const generationRef = useRef(0)

  const queryRef = useRef(query)
  const buildKeyRef = useRef(buildKey)
  const fetcherRef = useRef(fetcher)
  const getTotalRef = useRef(getTotal)
  const enabledRef = useRef(enabled)

  useEffect(() => {
    queryRef.current = query
    buildKeyRef.current = buildKey
    fetcherRef.current = fetcher
    getTotalRef.current = getTotal
    enabledRef.current = enabled
  })

  const writeCache = useCallback(
    (targetScope: string | number | null, key: string, page: TPage) => {
      const cache = getScopeCache<TPage>(targetScope)
      if (cache.has(key)) cache.delete(key)
      cache.set(key, { page, fetchedAt: Date.now() })
      while (cache.size > maxEntries) {
        const oldestKey = cache.keys().next().value
        if (oldestKey === undefined) break
        cache.delete(oldestKey)
      }
    },
    [maxEntries]
  )

  const touchCache = useCallback(
    (targetScope: string | number | null, key: string): CacheEntry<TPage> | undefined => {
      const cache = getScopeCache<TPage>(targetScope)
      const entry = cache.get(key)
      if (!entry) return undefined
      cache.delete(key)
      cache.set(key, entry)
      return entry
    },
    []
  )

  const abortAllInFlight = useCallback(() => {
    for (const entry of inFlightRef.current.values()) {
      entry.controller.abort()
    }
    inFlightRef.current.clear()
  }, [])

  const fetchDeduplicated = useCallback(
    (targetQuery: TQuery, targetKey: string): Promise<TPage> => {
      const existing = inFlightRef.current.get(targetKey)
      if (existing) return existing.promise

      const controller = new AbortController()
      const requestScope = scopeRef.current
      const promise = fetcherRef.current(targetQuery, controller.signal).then(
        (result) => {
          if (scopeRef.current === requestScope && !controller.signal.aborted) {
            writeCache(requestScope, targetKey, result)
          }
          return result
        }
      )
      const tracked = promise.finally(() => {
        const current = inFlightRef.current.get(targetKey)
        if (current && current.promise === tracked) {
          inFlightRef.current.delete(targetKey)
        }
      })
      inFlightRef.current.set(targetKey, { promise: tracked, controller })
      return tracked
    },
    [writeCache]
  )

  const prefetchPage = useCallback(
    (targetIndex: number) => {
      if (!enabledRef.current || scopeRef.current === null) return
      if (!Number.isInteger(targetIndex) || targetIndex < 0) return

      const currentQuery = queryRef.current
      const currentKey = buildKeyRef.current(currentQuery)
      const currentCache = getScopeCache<TPage>(scopeRef.current)
      const currentEntry = currentCache.get(currentKey)
      if (currentEntry) {
        const total = getTotalRef.current(currentEntry.page)
        const pageCount = Math.max(1, Math.ceil(total / currentQuery.pageSize))
        if (targetIndex >= pageCount) return
      }

      const targetQuery = { ...currentQuery, pageIndex: targetIndex }
      const targetKey = buildKeyRef.current(targetQuery)
      const cached = currentCache.get(targetKey)
      if (cached && Date.now() - cached.fetchedAt < ttlMs) return
      if (inFlightRef.current.has(targetKey)) return

      void fetchDeduplicated(targetQuery, targetKey).catch(() => {
        // Ignore background prefetch errors; active navigation handles errors directly.
      })
    },
    [fetchDeduplicated, ttlMs]
  )

  const prefetchAdjacent = useCallback(
    (resolvedQuery: TQuery, resolvedPage: TPage) => {
      const total = getTotalRef.current(resolvedPage)
      const pageCount = Math.max(1, Math.ceil(total / resolvedQuery.pageSize))
      if (resolvedQuery.pageIndex + 1 < pageCount) {
        prefetchPage(resolvedQuery.pageIndex + 1)
      }
      if (resolvedQuery.pageIndex > 0) {
        prefetchPage(resolvedQuery.pageIndex - 1)
      }
    },
    [prefetchPage]
  )

  useEffect(() => {
    if (scopeRef.current !== scopeKey) {
      scopeRef.current = scopeKey
      abortAllInFlight()
    }
  }, [scopeKey, abortAllInFlight])

  useEffect(() => {
    if (scopeKey === null) return
    const key = String(scopeKey)
    let listeners = scopeInvalidationListeners.get(key)
    if (!listeners) {
      listeners = new Set()
      scopeInvalidationListeners.set(key, listeners)
    }
    const handleInvalidate = () => {
      abortAllInFlight()
      setEpoch(getScopeEpoch(scopeKey))
      setReloadTick((tick) => tick + 1)
    }
    listeners.add(handleInvalidate)
    return () => {
      listeners.delete(handleInvalidate)
      if (listeners.size === 0) {
        scopeInvalidationListeners.delete(key)
      }
    }
  }, [scopeKey, abortAllInFlight])

  useEffect(() => {
    return () => {
      abortAllInFlight()
    }
  }, [abortAllInFlight])

  const queryKey = buildKey(query)

  useEffect(() => {
    if (!enabled || scopeKey === null) return

    let cancelled = false
    const generation = ++generationRef.current
    const activeQuery = query
    const activeKey = queryKey
    const activeScope = scopeKey
    const currentEpoch = getScopeEpoch(activeScope)

    const cached = touchCache(activeScope, activeKey)
    const isFresh = cached !== undefined && Date.now() - cached.fetchedAt < ttlMs

    async function run() {
      if (cached && isFresh) {
        await Promise.resolve()
        if (cancelled || generation !== generationRef.current) return
        setEpoch((prev) => (prev === currentEpoch ? prev : currentEpoch))
        setState({
          scopeKey: activeScope,
          displayPage: cached.page,
          error: null,
          isFetching: false,
          generation,
        })
        prefetchAdjacent(activeQuery, cached.page)
        return
      }

      await Promise.resolve()
      if (cancelled || generation !== generationRef.current) return

      setEpoch((prev) => (prev === currentEpoch ? prev : currentEpoch))
      setState((previous) => ({
        scopeKey: activeScope,
        displayPage: cached
          ? cached.page
          : previous.scopeKey === activeScope
            ? previous.displayPage
            : null,
        error: null,
        isFetching: true,
        generation,
      }))

      try {
        const result = await fetchDeduplicated(activeQuery, activeKey)
        if (cancelled || generation !== generationRef.current) return
        setState({
          scopeKey: activeScope,
          displayPage: result,
          error: null,
          isFetching: false,
          generation,
        })
        prefetchAdjacent(activeQuery, result)
      } catch (failure) {
        if (cancelled || generation !== generationRef.current) return
        setState((previous) => ({
          scopeKey: activeScope,
          displayPage: cached
            ? cached.page
            : previous.scopeKey === activeScope
              ? previous.displayPage
              : null,
          error: failure,
          isFetching: false,
          generation,
        }))
      }
    }

    void run()

    return () => {
      cancelled = true
    }
  }, [
    enabled,
    scopeKey,
    query,
    queryKey,
    reloadTick,
    ttlMs,
    touchCache,
    fetchDeduplicated,
    prefetchAdjacent,
  ])

  const setPageOptimistic = useCallback(
    (updater: (current: TPage) => TPage) => {
      const activeKey = buildKeyRef.current(queryRef.current)
      setState((previous) => {
        if (previous.scopeKey !== scopeKey || previous.displayPage === null) {
          return previous
        }
        const nextPage = updater(previous.displayPage)
        writeCache(scopeKey, activeKey, nextPage)
        return {
          ...previous,
          displayPage: nextPage,
        }
      })
    },
    [scopeKey, writeCache]
  )

  const invalidateAndReload = useCallback(() => {
    abortAllInFlight()
    if (scopeKey !== null) {
      invalidatePaginatedScope(scopeKey)
    } else {
      getScopeCache<TPage>(null).clear()
      setReloadTick((tick) => tick + 1)
    }
  }, [scopeKey, abortAllInFlight])

  const scopedPage = state.scopeKey === scopeKey ? state.displayPage : null
  const scopedError = state.scopeKey === scopeKey ? state.error : null
  const scopedFetching = state.scopeKey === scopeKey ? state.isFetching : false
  const isInitialLoading =
    enabled && scopeKey !== null && scopedPage === null && scopedError === null

  return {
    page: scopedPage,
    error: scopedError,
    isInitialLoading,
    isFetching: scopedFetching && scopedPage !== null,
    generation: state.generation,
    invalidationCount: epoch + reloadTick,
    prefetchPage,
    setPageOptimistic,
    invalidateAndReload,
  }
}
