"use strict";

function scaleMap(capture) {
  const imageWidth = Math.max(1, Number(capture.imageWidth) || 1);
  const imageHeight = Math.max(1, Number(capture.imageHeight) || 1);
  const screenWidth = Math.max(1, Number(capture.screenWidth) || 1);
  const screenHeight = Math.max(1, Number(capture.screenHeight) || 1);
  return {
    imageWidth: imageWidth,
    imageHeight: imageHeight,
    screenWidth: screenWidth,
    screenHeight: screenHeight,
    originX: Number(capture.originX) || 0,
    originY: Number(capture.originY) || 0,
    scaleX: screenWidth / imageWidth,
    scaleY: screenHeight / imageHeight,
  };
}

function imageToScreen(map, x, y) {
  return {
    x: Math.round(map.originX + Number(x) * map.scaleX),
    y: Math.round(map.originY + Number(y) * map.scaleY),
  };
}

module.exports = { scaleMap, imageToScreen };
