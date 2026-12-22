import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

async function host(page: Page, name: string) {
  await page.goto('/')
  await page.getByRole('button', { name: /Host a game/ }).click()
  await page.getByLabel('Display name').fill(name)
  await page.getByRole('button', { name: 'Create room' }).click()
  await expect(page.getByRole('heading', { name: 'Ready to draw?' })).toBeVisible()
  return (await page.locator('.invite-code').innerText()).split('\n')[0]
}

async function join(page: Page, name: string, code: string) {
  await page.goto('/')
  await page.getByRole('button', { name: /Join a room/ }).click()
  await page.getByLabel('Display name').fill(name)
  await page.getByLabel('Room code').fill(code)
  await page.getByRole('button', { name: 'Join game' }).click()
  await expect(page.getByRole('heading', { name: 'Ready to draw?' })).toBeVisible()
}

async function chooseWord(page: Page) {
  await expect(page.getByRole('heading', { name: 'Choose a word' })).toBeVisible()
  const option = page.locator('.word-options button').first()
  const word = await option.innerText()
  await option.click()
  await expect(page.getByText('Draw:', { exact: false })).toBeVisible()
  return word
}

async function markCanvas(page: Page) {
  const canvas = page.getByLabel('Shared drawing canvas')
  await expect(canvas).toHaveClass(/can-draw/)
  const box = await canvas.boundingBox()
  if (!box) throw new Error('Canvas is missing')
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  await page.mouse.up()
}

async function centerPixel(page: Page) {
  return page.getByLabel('Shared drawing canvas').evaluate((canvas: HTMLCanvasElement) =>
    Array.from(canvas.getContext('2d')!.getImageData(400, 300, 1, 1).data),
  )
}

async function guess(page: Page, word: string) {
  const input = page.getByLabel('Your guess')
  await input.fill(word)
  await input.press('Enter')
}

test('two independent players draw, guess, replay and start again', async ({ browser }) => {
  const first = await browser.newContext()
  const second = await browser.newContext()
  try {
    const a = await first.newPage()
    const b = await second.newPage()
    const code = await host(a, 'Ada')
    await join(b, 'Bob', code)
    await a.getByRole('button', { name: 'Start game' }).click()
    const word = await chooseWord(a)
    await a.evaluate(() => document.fonts.ready)
    await expect.poll(async () => {
      const toolbar = await a.locator('.toolbar').boundingBox()
      return toolbar ? toolbar.y + toolbar.height : Infinity
    }).toBeLessThanOrEqual(a.viewportSize()!.height)
    await expect(b.getByLabel('Your guess')).toBeEnabled()
    await expect(b.locator('.word-options')).toHaveCount(0)
    await expect(b.locator('.word-secret')).toHaveCount(0)
    const progress = a.getByRole('progressbar', { name: 'Ink remaining' })
    const allowance = Number(await progress.getAttribute('max'))
    expect(allowance).toBeGreaterThanOrEqual(10000)
    expect(allowance).toBeLessThanOrEqual(20000)
    await expect(b.getByRole('progressbar', { name: 'Ink remaining' })).toHaveAttribute('max', String(allowance))
    // Wide and narrow dots cost the same amount of ink.
    await a.getByLabel('Size', { exact: true }).selectOption('24')
    await markCanvas(a)
    await expect.poll(() => centerPixel(b)).not.toEqual([255, 255, 255, 255])
    await expect(progress).toHaveAttribute('value', String(allowance - 1))
    await a.getByRole('button', { name: 'Undo' }).click()
    await expect.poll(() => centerPixel(b)).toEqual([255, 255, 255, 255])
    await a.getByLabel('Size', { exact: true }).selectOption('4')
    await markCanvas(a)
    await expect.poll(() => centerPixel(b)).not.toEqual([255, 255, 255, 255])
    await a.getByRole('button', { name: 'Undo' }).click()
    await expect.poll(() => centerPixel(b)).toEqual([255, 255, 255, 255])
    await markCanvas(a)
    await expect.poll(() => centerPixel(b)).not.toEqual([255, 255, 255, 255])
    await expect(progress).toHaveAttribute('value', String(allowance - 3))
    await a.getByRole('button', { name: 'Eraser' }).click()
    await markCanvas(a)
    await expect.poll(() => centerPixel(b)).toEqual([255, 255, 255, 255])
    await expect(progress).toHaveAttribute('value', String(allowance - 3.5))
    await a.getByRole('button', { name: 'Undo' }).click()
    await expect.poll(() => centerPixel(b)).not.toEqual([255, 255, 255, 255])
    await guess(b, word)
    const secondWord = await chooseWord(b)
    await expect(a.getByLabel('Your guess')).toBeEnabled()
    await guess(a, secondWord)
    await expect(a.getByText('Final results')).toBeVisible()
    await a.getByRole('button', { name: 'Watch replays' }).click()
    await expect(a.getByLabel('Replay drawing')).toBeVisible()
    const position = a.getByLabel('Replay position')
    const max = await position.getAttribute('max')
    if (!max) throw new Error('Replay duration is missing')
    await position.fill(max)
    const replayPixel = () => a.getByLabel('Replay drawing').evaluate((canvas: HTMLCanvasElement) =>
      Array.from(canvas.getContext('2d')!.getImageData(400, 300, 1, 1).data),
    )
    await expect.poll(replayPixel).not.toEqual([255, 255, 255, 255])
    await a.getByRole('button', { name: 'Restart' }).click()
    await expect.poll(replayPixel).toEqual([255, 255, 255, 255])
    await a.getByRole('button', { name: 'Play', exact: true }).click()
    await a.getByRole('button', { name: 'Back to results' }).click()
    await a.getByRole('button', { name: 'Play again' }).click()
    await expect(a.getByRole('heading', { name: 'Choose a word' })).toBeVisible()
  } finally {
    await first.close()
    await second.close()
  }
})

test('reloading a guesser reconstructs canvas on mobile', async ({ browser }) => {
  const contexts = await Promise.all([
    browser.newContext(),
    browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }),
    browser.newContext(),
  ])
  try {
    const [a, b, c] = await Promise.all(contexts.map(context => context.newPage()))
    const code = await host(a, 'Ada')
    await join(b, 'Bob', code)
    await join(c, 'Cy', code)
    await a.getByRole('button', { name: 'Start game' }).click()
    await chooseWord(a)
    await markCanvas(a)
    await expect.poll(() => centerPixel(b)).not.toEqual([255, 255, 255, 255])
    const before = await centerPixel(b)
    await b.reload()
    await expect(b.getByLabel('Your guess')).toBeEnabled()
    await expect.poll(() => centerPixel(b)).toEqual(before)
    expect(await b.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  } finally {
    await Promise.all(contexts.map(context => context.close()))
  }
})
