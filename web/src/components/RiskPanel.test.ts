import { describe, expect, it } from 'vitest'
import { riskCardsForDisplay, riskPinForSite } from './RiskPanel'
import type { RiskSite } from '../types/risk'

const sites: RiskSite[] = [
  ['pu-luong-karst', 'Pu Luong Karst', 0.64],
  ['cuc-phuong', 'Cuc Phuong', 0.52],
  ['hoa-lu-trang-an', 'Hoa Lu / Trang An', 0.48],
  ['tam-diep', 'Tam Diep', 0.42],
  ['huong-son-lac-thuy', 'Huong Son – Lac Thuy', 0.38],
  ['kim-bang', 'Kim Bang', 0.32],
  ['van-long-nr-dong-tam', 'Van Long NR – Dong Tam', 0.27],
].map(([id, name, score]) => ({
  id: String(id), name: String(name), sample: false, score: Number(score), band: 'low', pinned: false,
  period: { start: 2017, end: 2025 }, patchCount: 1,
  source: 'risk-summary-2017-2025', limitations: 'screening', dimensions: [],
}))

const regionChoices = [
  { id: 'pu-luong-karst', name: 'Pu Luong Karst', kind: 'predefined' },
  { id: 'cuc-phuong', name: 'Cuc Phuong', kind: 'predefined' },
  { id: 'hoa-lu-trang-an', name: 'Hoa Lu / Trang An', kind: 'predefined' },
  { id: 'tam-diep', name: 'Tam Diep', kind: 'predefined' },
  { id: 'huong-son-lac-thuy', name: 'Huong Son – Lac Thuy', kind: 'predefined' },
  { id: 'kim-bang', name: 'Kim Bang', kind: 'predefined' },
  { id: 'van-long-nr-dong-tam', name: 'Van Long NR – Dong Tam', kind: 'predefined' },
  { id: 'overall', name: 'Overall · landscape', kind: 'overall' },
  { id: 'unknown', name: 'Unknown area', kind: 'predefined' },
]

const result = {
  baseline: 2017, current: 2025,
  metric: 'highest_scored_hotspot_priority_by_site' as const,
  source_script: 'risk-summary-2017-2025', config_hash: 'hash', validation: 'screening',
  limitations: 'screening', sites: [],
}

describe('Habitat risk region display and pins', () => {
  it('keeps all seven cards visible for every Step 00 region, Overall, and an unmatched region', () => {
    for (const region of regionChoices) {
      const cards = riskCardsForDisplay(sites, region)
      expect(cards.map((card) => card.site)).toEqual(sites)
    }
  })

  it('highlights only the selected region card and none for Overall or an unmatched region', () => {
    for (const region of regionChoices.slice(0, 7)) {
      const cards = riskCardsForDisplay(sites, region)
      expect(cards.filter((card) => card.highlighted).map((card) => card.site.id)).toEqual([region.id])
    }
    expect(riskCardsForDisplay(sites, regionChoices[7]).some((card) => card.highlighted)).toBe(false)
    expect(riskCardsForDisplay(sites, regionChoices[8]).some((card) => card.highlighted)).toBe(false)
  })

  it('keeps sorting independent of which region is highlighted', () => {
    const sorted = riskCardsForDisplay(sites, regionChoices[0])
      .sort((a, b) => b.site.score - a.site.score)
    expect(sorted.map((card) => card.site.id)).toEqual(sites.map((site) => site.id))
  })

  it('pins a non-selected card with its own region and gives each region a distinct pin identity', () => {
    const kimBang = sites[5]
    const pin = riskPinForSite(kimBang, 2017, 2025, result)
    expect(pin).toMatchObject({
      id: 'habitat-risk:2017-2025:kim-bang',
      area: 'Kim Bang', value: '32.0', source: 'risk-summary-2017-2025',
    })
    expect(Object.keys(pin).sort()).toEqual([
      'area', 'detail', 'id', 'label', 'limitations', 'period', 'source', 'step', 'unit', 'validation', 'value',
    ])
    expect(riskPinForSite(sites[0], 2017, 2025, result).id).not.toBe(pin.id)
  })

  it('keeps pinned ids and card-specific payloads stable when Step 00 changes', () => {
    const selectedPin = riskPinForSite(sites[0], 2017, 2025, result)
    const otherPin = riskPinForSite(sites[5], 2017, 2025, result)
    const pinIds = new Set<string>()
    const togglePin = (id: string) => pinIds.has(id) ? pinIds.delete(id) : pinIds.add(id)

    togglePin(selectedPin.id)
    togglePin(otherPin.id)
    expect(pinIds.has(selectedPin.id)).toBe(true)
    expect(pinIds.has(otherPin.id)).toBe(true)
    togglePin(otherPin.id)
    expect(pinIds.has(selectedPin.id)).toBe(true)
    expect(pinIds.has(otherPin.id)).toBe(false)
    togglePin(otherPin.id)

    expect(riskCardsForDisplay(sites, regionChoices[5]).map((card) => card.site.id)).toHaveLength(7)
    expect(pinIds.has(selectedPin.id)).toBe(true)
    expect(pinIds.has(otherPin.id)).toBe(true)
    expect(riskPinForSite(sites[0], 2017, 2025, result)).toEqual(selectedPin)
    expect(riskPinForSite(sites[5], 2017, 2025, result)).toEqual(otherPin)
  })
})
