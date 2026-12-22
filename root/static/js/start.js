const priceSlider = document.getElementById("price-slider")
const priceAmount = document.getElementById("price-amount")
const priceVolume = document.getElementById("price-volume")

if (priceSlider && priceAmount && priceVolume) {
  const freeMessages = Number(priceSlider.dataset.free)
  const pricePerThousand = Number(priceSlider.dataset.perThousand)
  const MESSAGES_PER_PRICE_UNIT = 1000

  function formatVolume(messageCount) {
    return messageCount.toLocaleString("en-US")
  }

  function updatePrice() {
    const messageCount = Number(priceSlider.value)
    const totalPrice =
      ((messageCount - freeMessages) / MESSAGES_PER_PRICE_UNIT) * pricePerThousand
    priceVolume.textContent = formatVolume(messageCount)
    priceAmount.setAttribute("amount", String(totalPrice))
  }

  priceSlider.addEventListener("input", updatePrice)
  updatePrice()
}
